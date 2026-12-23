"""Stand-in for a reviewed deployment. The fixture only records calls."""

from pathlib import Path
import os


def record(action: str) -> None:
    with Path(os.environ["FIXTURE_LEDGER"]).open("a") as log:
        print(action, file=log)


def register(fn):
    record("register")

    def invoke(*args, **kwargs):
        record("invoke")
        return fn(*args, **kwargs)

    return invoke


@register
def hello_demo(name: str) -> str:
    return "Hello " + name


if __name__ == "__main__":
    print("Registered hello_demo v7 in test.")
