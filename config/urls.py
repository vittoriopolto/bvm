from django.contrib.auth import views as auth_views
from django.urls import include, path

from bvm.forms import LoginForm

urlpatterns = [
    path("accedi/", auth_views.LoginView.as_view(authentication_form=LoginForm, redirect_authenticated_user=True), name="login"),
    path("esci/", auth_views.LogoutView.as_view(), name="logout"),
    path("password/", auth_views.PasswordChangeView.as_view(template_name="registration/password.html", success_url="/"), name="password_change"),
    path("", include("bvm.urls")),
]
