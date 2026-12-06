from shopapp.cart import Cart


def test_subtotal():
    cart = Cart("ana", [])
    cart.add_item("book", 10.0, 2)
    assert cart.subtotal() == 20.0
