# shop_demo

A small order-pricing codebase used to demo the ChangeEcho benchmark offline (no downloads, no Docker):
pricing and discounts, inventory, shipping, and an order builder that ties them together, with a ~50-test suite.

    python -m src.benchmark.cli run --project examples/shop_demo --src shop --out out/shop_demo --max-mutants 80
