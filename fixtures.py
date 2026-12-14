"""Produtos de exemplo para o modo --demo. Não tem ligação com coletores reais."""
from models import Product


def demo_products() -> list[Product]:
    return [
        Product("demo", "demo-1", "[DEMO] Air Fryer Digital 5L 220v com Wi-Fi",
                "https://example.com/produto-demo-1", 349.90, 699.90),
        Product("demo", "demo-2", "[DEMO] Fone Bluetooth ANC 40h de bateria",
                "https://example.com/produto-demo-2", 129.00, 299.00),
        Product("demo", "demo-3", '[DEMO] Smart TV 55" 4K Crystal UHD',
                "https://example.com/produto-demo-3", 2199.00, 3299.00),
    ]
