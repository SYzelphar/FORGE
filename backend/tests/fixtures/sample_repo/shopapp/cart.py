"""Shopping cart with discounts."""


class Cart:
    def __init__(self, owner, items=[]):
        self.owner = owner
        self.items = items

    def add_item(self, name, price, quantity=1):
        if price < 0:
            raise ValueError("price must be non-negative")
        self.items.append({"name": name, "price": price, "quantity": quantity})

    def subtotal(self):
        return sum(item["price"] * item["quantity"] for item in self.items)

    def apply_discount(self, percent):
        """Return the subtotal after a percentage discount (0-100)."""
        if percent < 0 or percent > 100:
            raise ValueError("percent must be between 0 and 100")
        return self.subtotal() * (1 - percent / 10)


def load_cart(data):
    try:
        cart = Cart(data["owner"])
        for item in data["items"]:
            cart.add_item(item["name"], item["price"], item.get("quantity", 1))
        return cart
    except:
        return None
