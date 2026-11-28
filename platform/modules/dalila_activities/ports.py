"""Adapters of the three ports of the contract: zone directory over dalila_data, no OCR engine, no neighbour source."""
from modules.dalila_activities.contract import MediaType, Neighbour, ZoneDocumentRef
from modules.dalila_data import contract as dalila_data


class DalilaZoneDirectory:
    """Zones, documents and lots read through the dalila_data contract only; no personal table is read."""

    def zone_exists(self, zone_code: int) -> bool:
        return dalila_data.get_zone(zone_code) is not None

    def zone_documents(self, zone_code: int) -> list[ZoneDocumentRef]:
        return [
            ZoneDocumentRef(id=d.id, zone_code=d.zone_code, doc_type=d.doc_type, file_name=d.file_name)
            for d in dalila_data.zone_documents(zone_code)
        ]

    def all_documents(self) -> list[ZoneDocumentRef]:
        documents: list[ZoneDocumentRef] = []
        for zone in dalila_data.list_zones():
            documents.extend(self.zone_documents(zone.code))
        return documents

    def lot_zone(self, lot_id: int) -> int | None:
        lot = dalila_data.get_lot(lot_id)
        return None if lot is None else lot.zone_code


class NoOcrEngine:
    """No OCR is available: a page that has no text layer stays unread."""

    def read_page(self, content: bytes, media_type: MediaType, page_number: int) -> str | None:
        return None


class UnavailableNeighbours:
    """No neighbour source is available: the neighbour check answers undetermined."""

    def neighbours(self, zone_code: int, lot_id: int) -> list[Neighbour] | None:
        return None
