"""Activate the paired Metabase and calculator images in one GitOps change."""

import argparse
import re
from pathlib import Path

OVERLAYS = Path("kustomization/metabase/overlays")
REGISTRY = "registry.faberge-eggs.ru/curves"
COMPONENT = "- ../../components/factor-analysis"
PROD_PATCH = "- path: factor-analysis.yaml"
IMAGES = ("metabase", "factor-analysis")


def image(name, tag):
    return f"- name: {REGISTRY}/{name}\n  newTag: {tag}\n"


def manifest(environment):
    return OVERLAYS / environment / "kustomization.yaml"


def activate(environment, sha):
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("Expected the full tested Git SHA")
    tag = f"sha-{sha}"
    if environment == "prod":
        dev = manifest("dev").read_text()
        if COMPONENT not in dev.splitlines() or any(
            dev.count(image(name, tag)) != 1 for name in IMAGES
        ):
            raise ValueError("Both dev images must match the tested SHA")
    target = manifest(environment)
    text = target.read_text()
    if COMPONENT not in text.splitlines():
        if "components:" in text or text.count("\npatches:\n") != 1:
            raise ValueError("Unexpected Metabase overlay structure")
        text = text.replace("\npatches:\n", f"\ncomponents:\n{COMPONENT}\npatches:\n")
    if environment == "prod" and PROD_PATCH not in text.splitlines():
        if text.count("- path: configuration.yaml\n") != 1:
            raise ValueError("Missing prod configuration patch")
        text = text.replace("- path: configuration.yaml\n", f"- path: configuration.yaml\n{PROD_PATCH}\n")
    for name in IMAGES:
        prefix = f"- name: {REGISTRY}/{name}\n"
        if prefix not in text and name == "factor-analysis":
            text = text.rstrip() + "\n" + image(name, tag)
            continue
        pattern = rf"^{re.escape(prefix)}  newTag: [^\n]+\n(?:  digest: [^\n]+\n)?"
        text, count = re.subn(pattern, image(name, tag), text, flags=re.MULTILINE)
        if count != 1 or text.count(prefix) != 1:
            raise ValueError(f"Expected a single {name} image")
    target.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=("dev", "prod"))
    parser.add_argument("sha")
    args = parser.parse_args()
    activate(args.environment, args.sha)
