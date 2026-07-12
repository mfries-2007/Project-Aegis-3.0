from app.services.delta_service import DeltaService

delta = DeltaService()

wallet = delta.get_wallet()

print(wallet)
