from django.urls import re_path

from .consumers import EClashQuizConsumer

websocket_urlpatterns = [
    re_path(r"^ws/clash/(?P<pin>\d{6})/$", EClashQuizConsumer.as_asgi()),
]
