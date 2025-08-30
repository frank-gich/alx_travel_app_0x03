from rest_framework import viewsets, status
from .models import Listing, Booking, Review, Payment
from .serializers import ListingSerializer, BookingSerializer, ReviewSerializer
from .serializers import PaymentSerializer

import requests
import uuid
from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.decorators import api_view
from .tasks import send_booking_confirmation_email



class ListingViewSet(viewsets.ModelViewSet):
    queryset = Listing.objects.all()
    serializer_class = ListingSerializer

class BookingViewSet(viewsets.ModelViewSet):
    queryset = Booking.objects.all()
    serializer_class = BookingSerializer
    def perform_create(self, serializer):
            booking = serializer.save()
            # Trigger Celery task
            send_booking_confirmation_email.delay(booking.user.email, booking.id)
        
class ReviewViewSet(viewsets.ModelViewSet):
    queryset = Review.objects.all()
    serializer_class = ReviewSerializer


@api_view(['POST'])
def initiate_payment(request):
    """
    Initiates a Chapa payment and stores the Payment record with 'Pending' status
    """
    serializer = PaymentSerializer(data=request.data)
    if serializer.is_valid():
        transaction_id = str(uuid.uuid4())

        payload = {
            "amount": str(serializer.validated_data['amount']),
            "currency": "ETB",
            "email": request.data.get("email"),
            "first_name": request.data.get("first_name"),
            "last_name": request.data.get("last_name"),
            "tx_ref": transaction_id,
            "callback_url": "https://your-domain.com/api/payments/verify/",
            "return_url": "https://your-domain.com/payment-success/",
            "customization[title]": "Travel Booking Payment",
            "customization[description]": f"Payment for booking {serializer.validated_data['booking_reference']}"
        }

        headers = {
            "Authorization": f"Bearer {settings.CHAPA_SECRET_KEY}",
            "Content-Type": "application/json",
        }

        try:
            response = requests.post(
                f"{settings.CHAPA_BASE_URL}/transaction/initialize",
                json=payload,
                headers=headers
            )
            data = response.json()

            if data.get('status') == 'success':
                Payment.objects.create(
                    booking_reference=serializer.validated_data['booking_reference'],
                    transaction_id=transaction_id,
                    amount=serializer.validated_data['amount'],
                    status="Pending"
                )
                return Response(data, status=status.HTTP_200_OK)
            else:
                return Response(data, status=status.HTTP_400_BAD_REQUEST)

        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
def verify_payment(request, transaction_id):
    """
    Verifies a Chapa payment by transaction_id and updates the Payment record
    """
    headers = {
        "Authorization": f"Bearer {settings.CHAPA_SECRET_KEY}",
    }

    try:
        response = requests.get(
            f"{settings.CHAPA_BASE_URL}/transaction/verify/{transaction_id}",
            headers=headers
        )
        data = response.json()

        payment = get_object_or_404(Payment, transaction_id=transaction_id)

        if data.get('status') == 'success' and data['data']['status'] == 'success':
            payment.status = "Completed"
        else:
            payment.status = "Failed"
        payment.save()

        return Response(data, status=status.HTTP_200_OK)

    except Exception as e:
        return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
