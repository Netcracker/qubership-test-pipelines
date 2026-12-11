import argparse
import os
import sys

import yaml

_LITERALS = {"true": True, "false": False, "null": None, "~": None}


def parse_value(value: str):
    """Coerce boolean/null literals; keep secrets and other values as plain strings."""
    if not value:
        return ""
    return _LITERALS.get(value.lower(), value)


def resolve_value(args_):
    """Return the new value from --value or from the environment variable
    named by --value-env.
    """
    if args_.value is not None:
        return args_.value
    try:
        return os.environ[args_.value_env]
    except KeyError:
        print(
            f"ERROR: Environment variable '{args_.value_env}' is not set.",
            file=sys.stderr,
        )
        sys.exit(1)


def set_new_value(data, path, value):
    keys = path.split("/")
    current = data
    for key in keys[:-1]:
        if key not in current:
            current[key] = {}
        elif not isinstance(current[key], (dict, list)):
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value


def main(args_):
    path_to_file = args_.file
    value = resolve_value(args_)
    if not value:
        print(
            f"WARNING: Empty value provided for path '{args_.path}' "
            f"in file '{path_to_file}'. The field will be set to an empty string.",
            file=sys.stderr,
        )
    try:
        with open(path_to_file) as f:
            data_ = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        print(f"YAML loading error: {exc}")
        sys.exit(1)
    except FileNotFoundError:
        print(f"File not found: {path_to_file}")
        sys.exit(1)
    set_new_value(data_, args_.path, parse_value(value))
    with open(path_to_file, "w") as f:
        yaml.dump(data_, f, default_flow_style=False, sort_keys=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Script for changing values in YAML files"
    )
    parser.add_argument("-f", "--file", required=True, help="Path to YAML file")
    parser.add_argument(
        "-p",
        "--path",
        required=True,
        help="Path to value to be changed (format: key1/key2/key3)",
    )
    value_group = parser.add_mutually_exclusive_group(required=True)
    value_group.add_argument("-v", "--value", help="New value")
    value_group.add_argument(
        "-e",
        "--value-env",
        metavar="VAR",
        help="Name of the environment variable holding the new value",
    )

    args = parser.parse_args()
    main(args)
