from datetime import timedelta
import hashlib
import json
import secrets
import threading
import uuid

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

import google_photos
import research
from server import PUBLIC, STATIC_TYPES, RequestProblem, _safe_config, _validate_request
from .models import Access, Audit, Batch, Invite, Rate

RESEARCH_SLOTS = threading.BoundedSemaphore(2)
PHOTO_SLOT = threading.BoundedSemaphore(1)


def csrf_failure(request, reason=""):
    return JsonResponse({"error": "Security check failed. Reload the page and try again."}, status=403)


def limited(key, cap, seconds=60):
    now = timezone.now()
    bucket = int(now.timestamp()) // seconds
    digest = hashlib.sha256(key.encode()).hexdigest()
    entry, _ = Rate.objects.get_or_create(key=f"{digest}:{bucket}",
                                          defaults={"expires": now + timedelta(seconds=seconds)})
    Rate.objects.filter(pk=entry.pk).update(count=F("count") + 1)
    entry.refresh_from_db()
    Rate.objects.filter(expires__lt=now).delete()
    return entry.count > cap


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def payload(request):
    if request.content_type != "application/json":
        raise RequestProblem(415, "Use application/json.")
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        raise RequestProblem(400, "Send valid JSON.") from None
    if not isinstance(data, dict):
        raise RequestProblem(400, "Send a JSON object.")
    return data


@require_http_methods(["GET", "POST"])
def sign_in(request):
    message = ""
    if request.method == "POST":
        username = request.POST.get("username", "").strip().lower()[:150]
        if limited("login-ip:" + request.META.get("REMOTE_ADDR", ""), 20, 300) or limited("login-user:" + username, 6, 300):
            return render(request, "account.html", {"page": "login", "error": "Too many attempts. Try again in five minutes."}, status=429)
        user = authenticate(request, username=username, password=request.POST.get("password", ""))
        if user is not None:
            access, _ = Access.objects.get_or_create(user=user)
            login(request, user)
            request.session["generation"] = str(access.generation)
            Audit.objects.create(actor=user, action="login")
            return redirect("/")
        message = "Sign-in failed. Check your details or ask your admin about access."
        Audit.objects.create(action="login_failed")
    return render(request, "account.html", {"page": "login", "error": message})


@require_POST
def sign_out(request):
    Audit.objects.create(actor=request.user, action="logout")
    logout(request)
    return redirect("/login")


@require_http_methods(["GET", "POST"])
def join(request):
    if request.method == "GET":
        return render(request, "account.html", {"page": "join"})
    if limited("join:" + request.META.get("REMOTE_ADDR", ""), 10, 300):
        return error("Too many attempts. Try again in five minutes.", 429)
    raw = request.POST.get("token", "")
    if len(raw) > 100:
        return error("Invite is invalid, expired or already used.")
    with transaction.atomic():
        invite = Invite.objects.filter(digest=hashlib.sha256(raw.encode()).hexdigest(), used=False,
                                       expires__gt=timezone.now()).select_related("user").first()
        if not invite:
            return render(request, "account.html", {"page": "join", "error": "Invite is invalid, expired or already used."}, status=400)
        form = SetPasswordForm(invite.user, request.POST)
        if form.is_valid():
            if not Invite.objects.filter(pk=invite.pk, used=False).update(used=True):
                return error("Invite is invalid, expired or already used.")
            form.save()
            Audit.objects.create(action="invite_redeemed", target=invite.user_id)
            return render(request, "account.html", {"page": "done"})
    return render(request, "account.html", {"page": "join", "errors": form.errors}, status=400)


@require_GET
def dashboard(request):
    if not request.user.is_staff:
        return error("Admin access required.", 403)
    return render(request, "account.html", {"page": "admin", "members": User.objects.order_by("username"),
                                            "audit": Audit.objects.order_by("-id")[:20]})


@require_POST
def accounts(request):
    if not request.user.is_staff:
        return error("Admin access required.", 403)
    try:
        data = payload(request)
        action = data.get("action")
        if not isinstance(action, str) or action not in {"invite", "approve", "disable", "revoke"}:
            return error("Choose a supported account action.")
        with transaction.atomic():
            audit = Audit.objects.create(actor=request.user, action="admin_attempt")
            if action == "invite":
                email = data.get("email", "")
                if not isinstance(email, str) or len(email) > 150:
                    return error("Enter a valid email address of at most 150 characters.")
                email = email.strip().lower()
                try:
                    validate_email(email)
                except ValidationError:
                    return error("Enter a valid email address.")
                user = User.objects.filter(username=email).first()
                if user and (user.is_active or user.is_staff):
                    return error("Active accounts and admins cannot be re-invited.", 409)
                if user:
                    user.set_unusable_password()
                    user.save(update_fields=["password"])
                    Invite.objects.filter(user=user, used=False).update(used=True)
                    Access.objects.filter(user=user).update(state="pending", generation=uuid.uuid4())
                else:
                    user = User.objects.create_user(email, email=email, is_active=False)
                    Access.objects.create(user=user)
                token = secrets.token_urlsafe(32)
                Invite.objects.create(user=user, digest=hashlib.sha256(token.encode()).hexdigest(),
                                      expires=timezone.now() + timedelta(hours=24))
                audit.target = user.pk
                audit.action = action
                audit.save(update_fields=["target", "action"])
                return JsonResponse({"invite": "/join#" + token, "expiresInHours": 24})
            if type(data.get("user")) is not int:
                return error("Choose an account.")
            user = User.objects.filter(pk=data["user"]).first()
            if user is None:
                return error("Account not found.", 404)
            if action == "disable" and user.is_active and user.is_staff:
                if User.objects.filter(is_staff=True, is_active=True).count() <= 1:
                    return error("The last active admin cannot be disabled.", 409)
            if action == "approve":
                if not user.has_usable_password():
                    return error("The member must choose a password through their invite first.", 409)
                user.is_active = True
                user.save(update_fields=["is_active"])
                Access.objects.filter(user=user).update(state="active")
            elif action == "disable":
                user.is_active = False
                user.save(update_fields=["is_active"])
                Access.objects.filter(user=user).update(state="deactivated")
                Invite.objects.filter(user=user, used=False).update(used=True)
            if action in {"disable", "revoke"}:
                Access.objects.filter(user=user).update(generation=uuid.uuid4())
            audit.target = user.pk
            audit.action = action
            audit.save(update_fields=["target", "action"])
        return JsonResponse({"ok": True})
    except RequestProblem as exc:
        return error(exc.message, exc.status)


@require_GET
def workspace(request, asset=None):
    if asset:
        return FileResponse((PUBLIC / asset).open("rb"), content_type=STATIC_TYPES[(PUBLIC / asset).suffix])
    content = (PUBLIC / "index.html").read_text()
    from django.utils.html import format_html
    controls = format_html('<nav class="frame account-nav" aria-label="Account">Signed in as {} · '
                           '<a href="/history">History</a> {} '
                           '<form method="post" action="/logout"><input type="hidden" name="csrfmiddlewaretoken" value="{}">'
                           '<button class="outline-button">Sign out</button></form></nav>',
                           request.user.username,
                           format_html('<a href="/admin">Admin</a>') if request.user.is_staff else "",
                           get_token(request))
    return HttpResponse(content.replace('<main class="frame"', str(controls) + '<main class="frame"'))


@require_GET
def config(request):
    result = _safe_config(research)
    photo_config = google_photos.settings()
    if photo_config["enabled"]:
        result["googlePhotos"] = photo_config
    return JsonResponse(result)


@require_POST
def research_api(request):
    try:
        inputs, locality = _validate_request(payload(request), _safe_config(research)["maxBatch"])
        if limited(f"research:{request.user.pk}", 10) or limited("research-global", 50, 3600):
            return error("Research limit reached. Try again later.", 429)
        if not RESEARCH_SLOTS.acquire(blocking=False):
            return error("Research is busy. Try again shortly.", 503)
        try:
            result = research.research(inputs, locality)
            if (not isinstance(result, dict) or result.get("mode") not in {"demo", "live"}
                    or not isinstance(result.get("results"), list) or len(result["results"]) != len(inputs)):
                return error("Research returned an invalid result.", 502)
            if len(json.dumps(result)) > 2 * 1024 * 1024:
                return error("The result is too large. Try a smaller batch.", 502)
            batch = Batch.objects.create(user=request.user, mode=result["mode"], count=len(inputs),
                                         result=result if result["mode"] == "demo" else None)
            Audit.objects.create(actor=request.user, action="research", target=batch.pk)
            return JsonResponse(result)
        except Exception:
            return error("Research failed. Check the local provider configuration.", 502)
        finally:
            RESEARCH_SLOTS.release()
    except RequestProblem as exc:
        return error(exc.message, exc.status)


@require_POST
def photos(request):
    try:
        data = payload(request)
        if set(data) != {"name", "address"}:
            return error("Provide the exact venue name and address.")
        name, address = _validate_request({"inputs": [data["name"], data["address"]]}, 2)[0]
        if len(name) > 160 or len(address) > 300:
            return error("The venue name or address is too long.")
        if limited(f"photos:{request.user.pk}", 5) or limited("photos-global", 20, 3600):
            return error("Photo limit reached. Try again later.", 429)
        if not PHOTO_SLOT.acquire(blocking=False):
            return error("A photo lookup is running. Try again shortly.", 503)
        try:
            return JsonResponse(google_photos.photos_for_branch(name, address))
        except Exception:
            return error("Photo lookup unavailable. Use the branch's Maps link.", 502)
        finally:
            PHOTO_SLOT.release()
    except RequestProblem as exc:
        return error(exc.message, exc.status)


@require_GET
def history(request):
    return render(request, "account.html", {"page": "history",
                                            "batches": Batch.objects.filter(user=request.user).order_by("-id")[:50]})


@require_GET
def download(request, batch_id):
    batch = Batch.objects.filter(user=request.user, pk=batch_id).first()
    if batch is None or batch.result is None:
        return error("Saved result not found.", 404)
    response = JsonResponse(batch.result)
    response["Content-Disposition"] = f'attachment; filename="kappy-research-{batch.pk}.json"'
    return response
