from accounts.models import User
from orders.models import Order
from cart.models import Cart
from orders.services import checkout
from django.core.exceptions import ValidationError

user = User.objects.get(pk=9)

before_orders = Order.objects.count()
cart = Cart.objects.get(user=user, status="active")
before_status = cart.status

try:
    checkout(user=user, address_id=1)
    print("ERROR: Checkout unexpectedly succeeded")
except ValidationError as exc:
    cart.refresh_from_db()

    print("Rejected:", exc)
    print("Orders unchanged:", Order.objects.count() == before_orders)
    print("Cart unchanged:", cart.status == before_status)
    print("Cart status:", cart.status)