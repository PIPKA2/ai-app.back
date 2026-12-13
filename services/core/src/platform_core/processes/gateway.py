import uvicorn


def main() -> None:
    uvicorn.run(
        "platform_core.bootstrap.apps:create_gateway",
        factory=True,
        host="0.0.0.0",
        port=8000,
    )


if __name__ == "__main__":
    main()
