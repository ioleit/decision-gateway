"""Upload dataset/out/ to Hugging Face as a pull request on the dataset repository.

    python upload.py                  # opens a new pull request
    python upload.py --pr 1           # adds a commit to pull request #1

The files on Hugging Face are replaced by the ones in out/, and files that are no longer in out/
are deleted, so the pull request shows the whole change. The answers/ folder is left alone,
because ../export.py uploads it separately. Needs HF_TOKEN with write access
and `pip install huggingface_hub`.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default="ioleit/discrim-picks")
    ap.add_argument("--pr", type=int, help="add the commit to this pull request instead of opening one")
    a = ap.parse_args()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True, check=True)  # noqa: S607
    api = HfApi()
    revision = f"refs/pr/{a.pr}" if a.pr else None
    have = set(api.list_repo_files(a.repo, repo_type="dataset", revision=revision))
    files = sorted(p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file())
    operations = [CommitOperationAdd(name, str(OUT / name)) for name in files]
    stale = [f for f in sorted(have - set(files)) if f != ".gitattributes" and not f.startswith("answers/")]
    operations += [CommitOperationDelete(name) for name in stale]
    info = api.create_commit(
        a.repo,
        repo_type="dataset",
        operations=operations,
        commit_message=f"Build from decision-gateway {commit.stdout.strip()[:12]}",
        revision=revision,
        create_pr=not a.pr,
    )
    print(info.pr_url or info.commit_url)


if __name__ == "__main__":
    main()
