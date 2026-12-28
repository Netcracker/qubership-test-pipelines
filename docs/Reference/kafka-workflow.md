# Kafka Workflow

## Overview

The reusable [`kafka.yaml`](../../.github/workflows/kafka.yaml:1) workflow tests the
[Qubership Kafka service](https://github.com/Netcracker/qubership-kafka) across PR, nightly,
and hardening scopes, plus a nightly Kafka 3 → KRaft → Kafka 4 migration job.

Kafka is the pilot service for moving test configuration and templates into the service
repository. The reusable workflow, shared actions, scripts, and common infrastructure remain
in `qubership-test-pipelines`; Kafka-specific templates and the unified workflow configuration
live in `qubership-kafka` under `integration-tests/pipeline`.

## Migration strategy

- Kafka switches to the new architecture in a single service-repository PR containing the
  migrated files and an updated pinned workflow SHA.
- The reusable workflow uses **service-local configurations only**. Other services keep using
  the existing shared action interfaces and defaults.
- Rollback is performed by restoring the previous pinned workflow SHA and compatible inputs.
- There are no legacy/service mode switches, no automatic fallback, and no new public
  `workflow_call`/`workflow_dispatch` inputs. `config_source`, `config_ref`,
  `service_config_path`, and `schema_version` are intentionally not introduced.

## Configuration structure

Target layout in `qubership-kafka`:

```text
integration-tests/pipeline/
  templates/
    kafka-service/          # all 12 Kafka templates
    zookeeper-service/      # zookeeper_install_APP_k8s.yml
  workflow-config/
    kafka.yaml              # unified configuration (jobs + migration)
  README.md
```

The monitoring template stays in `qubership-test-pipelines` (`templates/monitoring/vm_without_tests.yml`).
`install_monitoring` is called without `template_root`, so it resolves the template from the
default pipeline repository checkout rather than from `qubership-kafka`.

The workflow checks out `inputs.repository_name` at `inputs.service_branch` into
`service-test-config` using a sparse checkout limited to `integration-tests/pipeline`, so
the rest of the service repository is not fetched. It resolves the internal configuration
root:

```text
KAFKA_CONFIG_ROOT = service-test-config/integration-tests/pipeline
```

```yaml
- uses: actions/checkout@<sha>
  with:
    repository: ${{ inputs.repository_name }}
    ref: ${{ inputs.service_branch }}
    path: service-test-config
    sparse-checkout: |
      integration-tests/pipeline
    persist-credentials: false
```

The resolved commit SHA is exposed as the `prepare.config_sha` job output. Downstream jobs
check out the same repository at that SHA (with the same sparse checkout), keeping the
service configuration checkout independent of Helm chart checkouts (which may target older
releases).

The unified configuration is provided in this repository as a fixture at
[`tests/fixtures/kafka/workflow-config/kafka.yaml`](../../tests/fixtures/kafka/workflow-config/kafka.yaml:1).
It deduplicates the seven unique scenarios from the legacy
[`kafka.yaml`](../../workflow-config/kafka.yaml:1),
[`kafka_nightly.yaml`](../../workflow-config/kafka_nightly.yaml:1), and
[`kafka_hardening.yaml`](../../workflow-config/kafka_hardening.yaml:1) files.

### Scopes

Each job may declare a `scopes` list, for example:

```yaml
jobs:
  - name: Clean [${service_branch}] in non-TLS
    scopes: [pr, nightly]
    sequence: install
```

The `resolve_matrix` action filters jobs by the current scope before automation processing and
`envsubst`, then removes `scopes` from the runtime matrix. Jobs without `scopes` are kept for
every scope (legacy behavior). The expected matrix sizes are:

| Scope | Scenarios | Matrix jobs |
| --- | ---: | ---: |
| PR | 5 | 10 |
| Nightly | 6 | 12 |
| Hardening | 1 | 2 |

`Kafka-Migration` remains one additional nightly job outside the regular test matrix.

## Input parameters

<!-- markdownlint-disable line-length -->
| Parameter | Type | Required | Description | Default |
| --- | --- | --- | --- | --- |
| `repository_name` | string | No | Kafka repository name. | `Netcracker/qubership-kafka` |
| `service_branch` | string | No | Branch, tag, or commit of `qubership-kafka` used for config checkout, image tags, and deployments. | `main` |
| `pipeline_branch` | string | No | Deprecated; ignored. Pipeline files come from this workflow's commit. | - |
| `runner_type` | string | No | Runner type (`ubuntu-latest` or self-hosted). | `ubuntu-latest` |
| `service_versions_json` | string | No | Kafka image versions used as the second matrix dimension. | `qubership-docker-kafka-3`, `qubership-docker-kafka-4` |
| `scope` | string | No | Test scope: `pr`, `nightly`, or `hardening`. | `pr` |
| `skip_tests` | boolean | No | Skip all tests (for doc-only changes). | `false` |
| `allure` | boolean | No | Enable Allure report generation. | `true` |
| `verify_timeout_core_minutes` | number | No | Max minutes to wait for core verification. | `10` |
| `verify_timeout_serv_minutes` | number | No | Max minutes to wait for service verification. | `10` |
<!-- markdownlint-enable line-length -->

## Secrets

<!-- markdownlint-disable line-length -->
| Secret | Required | Description |
| --- | --- | --- |
| `AWS_S3_ACCESS_KEY_ID` | Yes | AWS access key for S3 and Allure storage. |
| `AWS_S3_ACCESS_KEY_SECRET` | Yes | AWS secret key for S3 and Allure storage. |
<!-- markdownlint-enable line-length -->

Runtime modifications that inject S3/Allure credentials are performed in-place on the
checked-out service configuration and are not printed to logs or captured as artifacts.

## Jobs

### prepare

Checks out `inputs.repository_name` at `inputs.service_branch` into `service-test-config`,
resolves the commit SHA (`config_sha`), and calls
[`resolve_matrix`](../../actions/shared/resolve_matrix/action.yml:1) with the service-local
config file:

```yaml
config-file: service-test-config/integration-tests/pipeline/workflow-config/kafka.yaml
```

It then reads the `migration` section from the same pinned configuration and exposes:

- `matrix`, `service_ready_max_retries`, `service_ready_retry_interval`,
  `service_ready_srvc_max_retries`, `service_images`
- `config_sha`
- `migration_zookeeper_template`, `migration_kafka_install_template`,
  `migration_kafka_migrate_template`, `migration_kafka_upgrade_template`,
  `migration_kafka3_image`, `migration_kafka4_image`

### Kafka-Test-Cases

Consumes `prepare` outputs, checks out the service repository at `config_sha` into
`service-test-config`, and passes `KAFKA_CONFIG_ROOT` as `template_root` to every
`helm_deploy` call. `install_monitoring` is invoked without `template_root` and therefore
uses the monitoring template from `qubership-test-pipelines`. All direct template reads and
S3/Allure YAML modifications use `KAFKA_CONFIG_ROOT`; shared scripts stay in the pipeline
repository.

Scenarios, image versions, deployment order, timeouts, job names, artifact names,
diagnostics, and `skip_tests` behavior are preserved.

### Kafka-Migration

Nightly-only job (`scope == 'nightly'`). Reads migration template references and image
replacement parameters from the same pinned service configuration (`migration` section) while
keeping the deployment sequence in the workflow:

1. Install ZooKeeper
2. Install Kafka 3 Core with ZooKeeper
3. Install Kafka 3 Service with ZooKeeper
4. Migrate Kafka Core to KRaft (Kafka 3)
5. Migrate Kafka Service to KRaft (Kafka 3)
6. Upgrade Kafka Core to Kafka 4
7. Upgrade Kafka Service to Kafka 4

Only the Core/Service Kafka 3 install/migrate steps and the Kafka 4 Core upgrade use an image
replacement; the Kafka 4 Service upgrade does not. `Kafka-Migration` is not part of the
regular test matrix.

### final-status-check

Depends on `prepare`, `Kafka-Test-Cases`, and `Kafka-Migration`. A failed `prepare` job now
fails the status check instead of being masked by skipped downstream jobs; intentional
`skip_tests` skips remain successful.

## Version management

- `prepare` resolves and pins `config_sha` from the `service_branch` checkout.
- `Kafka-Test-Cases` and `Kafka-Migration` check out the service configuration at that same
  `config_sha`, so matrix generation, templates, and migration parameters are consistent
  across jobs.
- Helm chart checkouts are independent and may use older releases or different branches.
- `service_branch` semantics for image tags and deployments are preserved.

## Migration order and rollback

Migration order: land this pipeline change first, then open the single `qubership-kafka` PR
with templates, the unified configuration, and the updated pinned workflow SHA. Keep the old
workflow SHA available so rollback is a simple revert of the caller workflows.

## Instructions for the subsequent qubership-kafka PR

1. Copy the 13 Kafka/ZooKeeper templates into `integration-tests/pipeline/templates/`:
   - The 12 Kafka templates from [`templates/kafka-service/`](../../templates/kafka-service/)
   - [`templates/zookeeper-service/zookeeper_install_APP_k8s.yml`](../../templates/zookeeper-service/zookeeper_install_APP_k8s.yml:1)
   The monitoring template [`templates/monitoring/vm_without_tests.yml`](../../templates/monitoring/vm_without_tests.yml:1)
   is not copied: `install_monitoring` keeps using it from `qubership-test-pipelines`.
2. Add the unified configuration
   [`tests/fixtures/kafka/workflow-config/kafka.yaml`](../../tests/fixtures/kafka/workflow-config/kafka.yaml:1)
   as `integration-tests/pipeline/workflow-config/kafka.yaml`.
3. Update all four Kafka caller workflows (PR, nightly, hardening, migration/manual dispatch)
   together to pin the new reusable workflow SHA.
4. Preserve the existing nightly and on-commit schedules and nightly status monitoring.

## Risks and open questions

- **Patched build compatibility** — `versions_file` and `pipeline_branch` interactions with
  patched builds must be re-validated after the service migration.
- **Premature automatic workflow SHA updates** — Renovate or similar tooling must not bump the
  reusable workflow SHA in `qubership-kafka` before the configuration migration lands.
- **Manual dispatch before service migration** — manually dispatching the new workflow SHA
  before the service repository gains `integration-tests/pipeline` will fail in `prepare`.
