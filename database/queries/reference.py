"""The lists staff choose from. Editable lists (carriers, categories, payment methods) are fixed defaults for the pilot; an admin screen comes in Phase 5."""

CARRIERS = ["DHL", "FedEx", "UPS", "Aramex", "DPD"]
PAYMENT_METHODS = {"cash": "Cash", "mpesa": "M-Pesa", "bank_transfer": "Bank transfer", "card": "Card"}
PACKAGING_TYPES = ["Box", "Envelope", "Bag", "Crate", "Pallet", "Other"]
# category -> warning shown to staff (restricted goods need care; this is a reminder, not customs advice)
CONTENT_CATEGORIES = {
    "Clothing and textiles": "", "Documents": "", "Electronics": "Batteries are restricted by most carriers. Check before accepting.",
    "Food and drink": "Perishables and liquids are restricted. Check the carrier's rules.", "Cosmetics and perfume": "Perfume and aerosols are often restricted (flammable).",
    "Medicine": "Medicine usually needs a prescription or permit. Check the destination's rules.", "Books and printed matter": "", "Shoes and bags": "",
    "Household goods": "", "Spare parts": "", "Gifts": "", "Other": "",
}
