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
from django.http import FileResponse, HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

import google_photos
import research
from server import PUBLIC, STATIC_TYPES, RequestProblem, _safe_config, _validate_request
from .models import Access, Audit, Batch, Invite
from .research_service import limited, run_research

PHOTO_SLOT = threading.BoundedSemaphore(1)


def csrf_failure(request, reason=""):
    return JsonResponse({"error": "Security check failed. Reload the page and try again."}, status=403)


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
    message = "Your session has ended. Sign in again to continue." if request.GET.get("expired") == "1" else ""
    if request.method == "POST":
        username = request.POST.get("username", "").strip().lower()[:150]
        if limited("login-ip:" + request.META.get("REMOTE_ADDR", ""), 20, 300) or limited("login-user:" + username, 6, 300):
            return render(request, "account.html", {"page": "login", "error": "Too many attempts. Try again in five minutes."}, status=429)
        user = authenticate(request, username=username, password=request.POST.get("password", ""))
        generation = Access.active_generation(user) if user is not None else None
        if generation is not None:
            login(request, user)
            request.session["generation"] = str(generation)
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
        return render(request, "account.html", {"page": "join", "error": "Too many attempts. Try again in five minutes."}, status=429)
    raw = request.POST.get("token", "")
    if len(raw) > 100:
        return render(request, "account.html", {"page": "join", "error": "Invite is invalid, expired or already used."}, status=400)
    with transaction.atomic():
        invite = Invite.objects.filter(digest=hashlib.sha256(raw.encode()).hexdigest(), used=False,
                                       expires__gt=timezone.now()).select_related("user").first()
        if not invite:
            return render(request, "account.html", {"page": "join", "error": "Invite is invalid, expired or already used."}, status=400)
        form = SetPasswordForm(invite.user, request.POST)
        if form.is_valid():
            if not Invite.objects.filter(pk=invite.pk, used=False).update(used=True):
                return render(request, "account.html", {"page": "join", "error": "Invite is invalid, expired or already used."}, status=400)
            form.save()
            Audit.objects.create(action="invite_redeemed", target=invite.user_id)
            return render(request, "account.html", {"page": "done"})
    return render(request, "account.html", {"page": "join", "errors": form.errors}, status=400)


@require_GET
def dashboard(request):
    if not request.user.is_staff:
        return error("Admin access required.", 403)
    return render(request, "account.html", {"page": "admin", "members": User.objects.select_related("access").order_by("username"),
                                            "audit": Audit.objects.select_related("actor").order_by("-id")[:20]})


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
                if not User.objects.filter(is_staff=True, is_active=True, access__state="active").exclude(pk=user.pk).exists():
                    return error("The last active admin cannot be disabled.", 409)
            if action == "approve":
                if not user.has_usable_password():
                    return error("The member must choose a password through their invite first.", 409)
                user.is_active = True
                user.save(update_fields=["is_active"])
                Access.objects.update_or_create(user=user, defaults={"state": "active"})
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
    navigation = render_to_string("navigation.html", {"page": "research"}, request=request)
    return HttpResponse(content.replace("<!-- account navigation -->", navigation))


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
        data = payload(request)
        if data.keys() - {"inputs", "locality"}:
            raise RequestProblem(400, "Expected an object with inputs and optional locality.")
        return JsonResponse(run_research(request.user, data.get("inputs"), data.get("locality", "Phnom Penh")))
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
