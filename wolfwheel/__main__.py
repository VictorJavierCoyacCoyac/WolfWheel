import sys


def main():
    if "--watch" in sys.argv:
        from .watch import main as watch_main
        return watch_main()
    if "--cli" in sys.argv:
        sys.argv.remove("--cli")
        from .cli import main as cli_main
        return cli_main()
    from .ui.app import main as ui_main
    return ui_main(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
