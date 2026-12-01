from django.http import JsonResponse
from django.shortcuts import redirect
from django.contrib.auth import logout
from django.core.exceptions import DisallowedHost

import google_photos
from server import PUBLIC_ASSETS, SECURITY_HEADERS
from .models import Access


class BoundaryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            request.get_host()
            response = self.get_response(request)
        except DisallowedHost:
            response = JsonResponse({"error": "The request could not be handled."}, status=400)
        for key, value in SECURITY_HEADERS.items():
            if key == "Referrer-Policy":
                value = "same-origin"
            if key == "Content-Security-Policy" and google_photos.settings()["enabled"]:
                hosts = " ".join("https://" + host for host in sorted(google_photos.IMAGE_HOSTS))
                value = value.replace("img-src 'self' data:;", "img-src 'self' data: " + hosts + ";")
            response[key] = value
        return response


class AccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def session_is_current(request):
        generation = Access.active_generation(request.user)
        return generation is not None and str(generation) == request.session.get("generation")

    def __call__(self, request):
        if request.user.is_authenticated and not self.session_is_current(request):
            logout(request)
        public = request.path in ("/login", "/join") or request.path[1:] in PUBLIC_ASSETS
        if not public and not request.user.is_authenticated:
            if request.path.startswith("/api/"):
                return JsonResponse({"error": "Sign in to continue."}, status=401)
            return redirect("/login")
        response = self.get_response(request)
        # Provider calls may finish after this session was revoked.
        if request.path in ("/api/research", "/api/google-photos") and not self.session_is_current(request):
            logout(request)
            return JsonResponse({"error": "Sign in to continue."}, status=401)
        return response
