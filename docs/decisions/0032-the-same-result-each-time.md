# 0032 The same result each time

**Date:** 2027-01-02

**Decision:** The same commit gives the same bytes on each computer, and the tests use each end of the Python range.

**The package:** `tools/build_package.py` builds it from the files that git knows. Each file gets the time of the
commit and fixed rights. The check `package` builds it two times and compares each byte. The second build has another
folder, another time zone, another hash seed, another umask and another order of the files.

**What the check found:** Setuptools wrote the umask of the person into the package. So two persons had two packages
of one commit. The tool now sets the umask itself.

**The oldest and the newest Python:** `pyproject.toml` allows 3.13 only. The job `python 3.13.0` runs each test on the
first version. The job `checks` runs them on the newest version that GitHub holds. A test compares the two numbers in
the workflows with `pyproject.toml`.

**Each night:** `nightly.yml` runs the tests on both versions. It asks for the newest Python, also when the image of
GitHub holds an older one. It also looks for known faults in each package. GitHub sends a mail for a red run.

**Limits:**
- The check `package` covers one version of setuptools, the one in `requirements.lock`.
- It builds on Linux only, because the program runs on Linux only.
- GitHub stops a timed workflow after 60 days with no commit in the repository.

**Rejected:**
- A source package. Nobody asked for one, and the commit on GitHub holds the same files.
- Python 3.14. It needs its own decision, because the full tests with the public files ran on 3.13 only.
