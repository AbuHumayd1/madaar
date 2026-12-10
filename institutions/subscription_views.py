from django.db.models import F
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from tenants.querysets import resolve_institution_context
from .models import Institution, PaymentTransaction
from . import subscriptions


class WorkspaceSubscriptionView(APIView):
    permission_classes = [IsAuthenticated]

    def institution(self, request):
        institution = resolve_institution_context(request, {'institution_admin'}, require_entitlement=False)
        if institution.workspace_mode != Institution.WorkspaceMode.FULL_WORKSPACE:
            raise NotFound()
        return institution

    def get(self, request):
        return Response(subscriptions.snapshot(self.institution(request)))

    def patch(self, request):
        institution = self.institution(request)
        if not isinstance(request.data, dict) or set(request.data) != {'plan'}:
            raise ValidationError('Provide the selected plan only.')
        subscriptions.select_plan(institution, request.data['plan'], request.user)
        institution.refresh_from_db()
        return Response(subscriptions.snapshot(institution))

    def post(self, request, action):
        institution = self.institution(request)
        if action == 'verify':
            if not isinstance(request.data, dict) or set(request.data) != {'reference'} or not isinstance(request.data['reference'], str):
                raise ValidationError('Provide a payment reference only.')
            payment = PaymentTransaction.objects.select_related('subscription').filter(
                subscription__institution=institution, provider_reference=request.data['reference'], provider='paystack', mode=F('subscription__mode')).first()
            if payment is None:
                raise NotFound()
            subscriptions.verify_payment(payment, request.user)
            institution.refresh_from_db()
            return Response(subscriptions.snapshot(institution))
        if request.data:
            raise ValidationError('No payment amounts, plan codes or access values are accepted.')
        if action == 'initialize':
            return Response(subscriptions.initialize(institution, request.user))
        if action == 'test-activate':
            subscriptions.simulate(institution, request.user)
            institution.refresh_from_db()
            return Response(subscriptions.snapshot(institution))
        raise NotFound()


class PaystackWebhookView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if len(request.body) > 256_000:
            raise ValidationError('Event too large.')
        subscriptions.receive_webhook(request.body, request.headers.get('x-paystack-signature'))
        return Response({'received': True})
