"""HTTP-style handlers."""

from shopapp.auth import hash_password, login
from shopapp.cart import Cart
from shopapp.db import get_connection

db = get_connection()


def register(request):
    password_hash = hash_password(request["password"])
    return db.insert_user(request["username"], password_hash)


def checkout(request):
    user = login(request["username"], request["password"], db)
    if user is None:
        return {"error": "invalid credentials"}
    cart = Cart(user["username"])
    for item in request["items"]:
        cart.add_item(item["name"], item["price"], item.get("quantity", 1))
    total = cart.apply_discount(request.get("discount", 0))
    return {"total": total}
