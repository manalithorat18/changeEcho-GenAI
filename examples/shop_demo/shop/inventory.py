"""Stock keeping."""


class Inventory:
    def __init__(self, stock=None):
        self._stock = dict(stock or {})

    def available(self, sku):
        return self._stock.get(sku, 0)

    def reserve(self, sku, qty):
        if qty <= 0:
            raise ValueError("qty must be positive")
        if qty > self.available(sku):
            return False
        self._stock[sku] = self.available(sku) - qty
        return True

    def restock(self, sku, qty):
        if qty <= 0:
            raise ValueError("qty must be positive")
        self._stock[sku] = self.available(sku) + qty

    def low_stock(self, threshold=5):
        return sorted(sku for sku, qty in self._stock.items() if qty <= threshold)
