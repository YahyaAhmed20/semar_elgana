
from unittest.mock import patch

from accounts.models import User
from cart.models import Cart, CartItem
from orders.models import Order, OrderItem, OrderStatusHistory
from orders.services import checkout


user = User.objects.get(pk=9)
cart = Cart.objects.get(user=user, status=Cart.Status.ACTIVE)

before_orders = Order.objects.count()
before_items = OrderItem.objects.count()
before_history = OrderStatusHistory.objects.count()

original_cart_status = cart.status
original_cart_items = list(
    CartItem.objects.filter(cart=cart).values_list(
        "pk", "quantity"
    )
)

try:
    with patch(
        "orders.services.OrderStatusHistory.objects.create",
        side_effect=RuntimeError("SIMULATED_HISTORY_FAILURE"),
    ):
        checkout(user=user, address_id=1)

    print("ERROR: Checkout unexpectedly succeeded")

except RuntimeError as exc:
    print("Simulated failure:", exc)

cart.refresh_from_db()

print("Orders unchanged:", Order.objects.count() == before_orders)
print("OrderItems unchanged:", OrderItem.objects.count() == before_items)
print(
    "History unchanged:",
    OrderStatusHistory.objects.count() == before_history,
)
print("Cart status unchanged:", cart.status == original_cart_status)
print(
    "Cart items unchanged:",
    list(
        CartItem.objects.filter(cart=cart).values_list(
            "pk", "quantity"
        )
    ) == original_cart_items,
)
print("Current cart status:", cart.status)
