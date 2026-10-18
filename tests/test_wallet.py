from app.services.delta_service import DeltaService


def main():
    delta = DeltaService()

    wallet = delta.get_wallet()

    print(wallet)


if __name__ == "__main__":
    main()
