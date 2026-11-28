# Adopts the repo, which existed before infra/github did, into this state
# (ADR 006 in todofixthis/terraform-github-repository). Delete this file in a
# follow-up PR once applied: left in, a module release that renames one of
# these addresses fails the plan.
import {
  id = "paddock"
  to = module.repository.github_branch_default.this
}

import {
  id = "paddock"
  to = module.repository.github_repository.this
}

import {
  id = "paddock"
  to = module.repository.github_repository_dependabot_security_updates.this
}

import {
  id = "paddock"
  to = module.repository.github_repository_vulnerability_alerts.this
}

# The hand-made ruleset covering both trunk branches, rewritten in place to
# protect develop alone; the module creates trunk["main"] in the same apply
import {
  id = "paddock:22136884"
  to = module.repository.github_repository_ruleset.trunk["develop"]
}
