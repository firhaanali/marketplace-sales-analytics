from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
import pandas as pd


@dataclass
class ParsedOrders:
    df: pd.DataFrame
    # Kolom wajib ada setelah parse:
    # order_id, seller_sku, variation, product_name, quantity,
    # net_sales, handling_fee, order_status, paid_time, bulan, marketplace

@dataclass
class ParsedIncome:
    df: pd.DataFrame
    # Kolom wajib ada setelah parse:
    # order_id, total_fees, platform_discounts, settlement_amount,
    # settled_time, marketplace

@dataclass
class ParsedReturn:
    order_id: str
    bulan: str
    marketplace: str
    tipe_retur: str          # "full_return" | "partial_return"
    refund_subtotal: float
    fees_tetap: float
    settlement_retur: float
    kerugian_komisi: float
    kerugian_total: float


class BaseMarketplaceParser(ABC):
    """
    Interface yang harus diimplementasi oleh setiap marketplace.
    Pipeline core (cleaner, joiner, calculator) hanya bicara ke interface ini,
    tidak tahu apakah datanya dari TikTok, Tokopedia, atau Shopee.
    """

    marketplace_name: str = ""

    REQUIRED_ORDER_COLS: list[str] = []
    REQUIRED_INCOME_COLS: list[str] = []

    @abstractmethod
    def parse_orders(self, filepath: Path) -> ParsedOrders:
        ...

    @abstractmethod
    def parse_income(self, filepath: Path) -> ParsedIncome:
        ...

    @abstractmethod
    def validate_order_file(self, filepath: Path) -> list[str]:
        ...

    @abstractmethod
    def validate_income_file(self, filepath: Path) -> list[str]:
        ...

    def parse_returns(self, filepath: Path) -> list[ParsedReturn]:
        return []


def get_parser(marketplace: str) -> BaseMarketplaceParser:
    from services.parsers.tiktok_parser import TikTokParser
    from services.parsers.shopee_parser import ShopeeParser

    parsers = {
        "tiktok":  TikTokParser,
        "shopee":  ShopeeParser,
    }

    if marketplace not in parsers:
        raise ValueError(f"Marketplace '{marketplace}' belum didukung. Tersedia: {list(parsers.keys())}")

    return parsers[marketplace]()
