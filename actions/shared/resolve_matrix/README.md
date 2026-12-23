# 🚀 Resolve Test Matrix Action

GitHub Action that prepares a reusable test workflow: checks out the pipeline repository,
calculates verification timeouts, resolves the latest service release tag, and generates the
test matrix from `workflow-config`.

---

## Features

- Checks out the pipeline repository at the workflow commit into the
  `qubership-test-pipelines` subdirectory of the workspace
- Validates `scope` against an allowed list and selects
  `workflow-config/<component>.yaml` (`pr`) or `workflow-config/<component>_<scope>.yaml`
- Accepts an explicit `config-file` path (resolved relative to `GITHUB_WORKSPACE`)
  for service-local configurations
- Filters `jobs[]` by the `scopes` field (when present) and removes `scopes`
  from the runtime matrix; legacy configs without `scopes` are unchanged
- Converts verification timeouts into retry counts and a retry interval
- Resolves the latest release tag via `gh api`
- Runs the bundled `matrix.sh`, so the script travels with the action
- Optionally parses `service-versions-json` into an additional matrix dimension

---

## 📌 Inputs

| Name | Description | Required | Default |
| --- | --- | --- | --- |
| `component` | Workflow config prefix used to locate `workflow-config/<component>.yaml` (e.g. `cassandra`). | Yes | - |
| `repository-name` | Service repository (`org/repo`) used to resolve the latest release tag. | Yes | - |
| `service-branch` | Service branch passed to `matrix.sh` and substituted into the config. | Yes | - |
| `pipeline-repository` | Repository that contains the test pipeline. Pass `${{ job.workflow_repository }}` from a reusable workflow. | Yes | - |
| `pipeline-ref` | Commit of the pipeline workflow. Pass `${{ job.workflow_sha }}` from a reusable workflow. | Yes | - |
| `scope` | Test scope. Must be listed in `allowed-scopes`. | No | `pr` |
| `allowed-scopes` | Comma-separated list of scopes accepted by the workflow (e.g. `pr,nightly,hardening`). | No | `pr,nightly` |
| `verify-timeout-minutes` | Minutes to wait for core component verification. | No | `15` |
| `verify-timeout-serv-minutes` | Minutes to wait for service component verification. When empty, the service retry output is not produced. | No | `""` |
| `retry-interval-seconds` | Seconds between verification attempts. Must be greater than zero. | No | `10` |
| `service-versions-json` | Optional JSON array of service image versions used as an extra matrix dimension. | No | `""` |
| `config-file` | Optional explicit workflow config path, resolved relative to `GITHUB_WORKSPACE`. When empty, the scope-specific `workflow-config/<component>[_<scope>].yaml` is used. | No | `""` |

All numeric inputs must be non-negative integers; `retry-interval-seconds` must be greater
than zero.

---

## 📌 Outputs

| Name | Description |
| --- | --- |
| `matrix` | Test matrix as a JSON array, produced by `matrix.sh`. |
| `service-ready-max-retries` | Maximum core verification retries, computed as `verify-timeout-minutes * 60 / retry-interval-seconds`. |
| `service-ready-retry-interval` | Retry interval with the `s` suffix (e.g. `10s`). |
| `service-ready-srvc-max-retries` | Maximum service verification retries. Empty unless `verify-timeout-serv-minutes` is set. |
| `service-images` | Service image versions as a compact JSON array. Empty unless `service-versions-json` is set. |

Action outputs are available through `steps.<step-id>.outputs.<output-name>`. A `prepare`
job must map them to job outputs so downstream jobs can read them through
`needs.prepare.outputs.*`.

---

## How it works

1. **Checkout pipeline** — `actions/checkout` clones `pipeline-repository` at `pipeline-ref`
   into `qubership-test-pipelines` with `persist-credentials: false`.
2. **Timeouts** — validates the numeric inputs, then computes retry counts and the retry
   interval. Service retries are computed only when `verify-timeout-serv-minutes` is set.
3. **Latest tag** — `gh api "repos/<repository-name>/releases/latest" --jq '.tag_name'`
   using `github.token`; the job needs `contents: read`.
4. **Matrix** — verifies that `scope` is in `allowed-scopes`, selects the config file
   (either the explicit `config-file` or the scope-specific `workflow-config` path), and
   runs the bundled `matrix.sh` from the pipeline checkout:
   `bash <action_path>/matrix.sh "$LATEST_TAG" "$CONFIG_FILE" "$SERVICE_BRANCH"`.
   `matrix.sh` filters `jobs[]` by the current scope and removes `scopes`; jobs without a
   `scopes` list are kept. When `config-file` is set, the action first validates that every
   job declares a non-empty, supported `scopes` array and that at least one job matches the
   requested scope. Automation processing, `envsubst`, and matrix output are unchanged.
5. **Service images** — when `service-versions-json` is set, compacts the array with
   `jq -c` and exposes it as `service-images`.

---

## Usage

```yaml
jobs:
  prepare:
    if: ${{ !inputs.skip_tests }}
    runs-on: ${{ inputs.runner_type }}
    permissions:
      contents: read
    outputs:
      matrix: ${{ steps.prepare.outputs.matrix }}
      service_ready_max_retries: ${{ steps.prepare.outputs.service-ready-max-retries }}
      service_ready_retry_interval: ${{ steps.prepare.outputs.service-ready-retry-interval }}
    steps:
      - name: Resolve test matrix
        id: prepare
        uses: $/actions/shared/resolve_matrix
        with:
          pipeline-repository: ${{ job.workflow_repository }}
          pipeline-ref: ${{ job.workflow_sha }}
          component: cassandra
          repository-name: ${{ inputs.repository_name }}
          service-branch: ${{ inputs.service_branch }}
          scope: ${{ inputs.scope }}
          allowed-scopes: pr,nightly
          verify-timeout-minutes: ${{ inputs.verify_timeout_minutes }}
```

Workflows that also need service retries and image versions (for example Kafka) accept two
extra inputs and map two extra outputs:

```yaml
# step inputs
with:
  verify-timeout-minutes: ${{ inputs.verify_timeout_core_minutes }}
  verify-timeout-serv-minutes: ${{ inputs.verify_timeout_serv_minutes }}
  service-versions-json: ${{ inputs.service_versions_json }}

# job outputs
outputs:
  service_ready_srvc_max_retries: ${{ steps.prepare.outputs.service-ready-srvc-max-retries }}
  service_images: ${{ steps.prepare.outputs.service-images }}
```

The downstream job consumes the values through `needs.prepare.outputs.matrix`,
`needs.prepare.outputs.service_ready_max_retries`, and so on.

---

## Notes

- The action checks out the pipeline into `qubership-test-pipelines` rather than the
  workspace root, so it does not overwrite another checkout in the same job.
- `workflow-config/**` is read from that checkout. The `matrix.sh` script itself is bundled
  with the action and invoked through `github.action_path`.
- The runner must provide `git`, `jq`, `yq`, `envsubst`, and `sudo`. `matrix.sh` installs
  `dos2unix` through `sudo apt install`, which assumes a Debian-based runner (`ubuntu-latest`
  or a compatible self-hosted runner).
- `scope` is validated against `allowed-scopes` before the config file is selected: `pr`
  maps to `<component>.yaml`, every other scope to `<component>_<scope>.yaml`. When
  `config-file` is set, it is resolved relative to `GITHUB_WORKSPACE` and used without
  fallback.
- `matrix.sh` writes the matrix to `GITHUB_OUTPUT` and prints the generated JSON to the log.
- `matrix.sh` filters `jobs[]` by the current scope and strips `scopes`; jobs without a
  `scopes` list are kept for backward compatibility. For explicit `config-file` inputs, the
  action additionally validates that every job declares a non-empty `scopes` array of
  supported values and that at least one job matches the requested scope.
- When consumed from another repository, pin the action to a full 40-character commit SHA
  with the release tag as a trailing comment. Never use `@main` or short SHAs.
