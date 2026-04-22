"""Portfolio Analytics Agent — CLI entry point."""

import logging

from portfolio_agent import PortfolioAgent

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)


def main() -> None:
    with PortfolioAgent() as agent:
        print("\n" + "=" * 60)
        print("  Portfolio Analytics Agent  (type 'quit' to exit)")
        print("=" * 60 + "\n")
        while True:
            try:
                question = input("Q: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye!")
                break
            if not question:
                continue
            if question.lower() in ("quit", "exit", "q"):
                break
            print(f"\nA: {agent.answer_question(question)}\n")


if __name__ == "__main__":
    main()
