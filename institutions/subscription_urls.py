from django.urls import path
from .subscription_views import WorkspaceSubscriptionView, PaystackWebhookView

urlpatterns = [
    path('subscription/', WorkspaceSubscriptionView.as_view(), name='workspace-subscription'),
    path('subscription/<str:action>/', WorkspaceSubscriptionView.as_view(), name='workspace-subscription-action'),
    path('paystack/webhook/', PaystackWebhookView.as_view(), name='paystack-webhook'),
]
