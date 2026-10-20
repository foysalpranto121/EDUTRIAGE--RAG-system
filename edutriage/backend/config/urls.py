from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.system.views import home

api_v1 = [
    path("auth/", include("apps.accounts.urls")),
    path("system/", include("apps.system.urls")),
    path("", include("apps.curriculum.urls")),
    path("", include("apps.tutor.urls")),
    path("", include("apps.research.urls")),
    path("", include("apps.annotation.urls")),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

urlpatterns = [
    path("", home, name="home"),
    path("admin/", admin.site.urls),
    path("api/v1/", include(api_v1)),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
