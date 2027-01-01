# 0001: a check belongs to one head commit

**What:** CI runs on each push and on each pull request, and always reads the head commit. `tools/land.py` merges only
when the head commit has a green check `checks` from GitHub Actions, each other check is green too, and the branch is
not behind `main`. It also asks for the branch itself, because a pull request can show its old head for some seconds
after a push. The merge call names the head commit, so GitHub refuses when a new push came in between.
The call also names the noreply address of the head commit as author, and the tool reads the merge commit after it.
Without that, GitHub can write the real address of an account into `main`.

**Why.** A pull request from a fork has no push here. By default that event reads a merge commit that GitHub makes, so
the workflow names the head commit. A head that is not behind `main` has the same files after a squash as before it.

**Rejected.** The event `pull_request_target`: it runs the code of a stranger with the rights of this repository. A
queue bot: the brief forbids it. A merge of a branch that is behind: nothing tested that combination.
