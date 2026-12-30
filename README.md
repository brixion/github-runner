# Brixion GitHub Actions Runner

This repository contains a `Dockerfile` to build a custom container image for a self-hosted GitHub Actions runner. The image is based on the official `actions-runner` image and includes a variety of common tools and dependencies needed for modern CI/CD workflows.

## Purpose

The primary goal of this custom runner is to provide a pre-configured environment with necessary software, reducing setup time within workflow jobs and ensuring consistent builds.

## Base Image

*   **`ghcr.io/actions/actions-runner:latest`**

## Included Software

This image comes with the following software and tools pre-installed:

### Languages & Runtimes

*   **Node.js 18.x**: A modern version of Node.js for JavaScript-based tools and applications.
*   **Python 3**: The latest stable version of Python available in the base image's repositories.
*   **PHP 8.1–8.6**: PHP 8.5 remains the default `php` command. Use `php8.1` through `php8.6` for a specific version. Common extensions include mbstring, intl, mysqli, pdo_mysql, gd, soap, xml, zip, curl, bcmath and opcache. PHP 8.6 includes Xdebug and Imagick only when their packages are available from the PHP PPA at build time.

### Package Managers

*   **npm** (via Node.js)
*   **yarn**: A popular JavaScript package manager.
*   **pip3** (via Python 3)
*   **Composer**: PHP dependency manager, installed globally and available system-wide.

### Cloud & DevOps Tools

*   **AWS SAM CLI**: The AWS Serverless Application Model (SAM) Command Line Interface for building and deploying serverless applications.
*   **Git & Git LFS**: For version control and handling large files.

### Build Tools & Libraries

A comprehensive set of build tools and libraries are included to compile native extensions and other software:
*   `build-essential`
*   `autoconf`, `automake`, `libtool`
*   `libssl-dev`, `libxml2-dev`, `zlib1g-dev`, `libonig-dev`, `libzip-dev`, `libcurl4-openssl-dev`

### Linters & Utilities

*   **@redocly/cli**: For OpenAPI documentation generation and validation.
*   **yamllint**: A linter for YAML files.
*   Standard utilities like `curl`, `wget`, `unzip`, `zip`, `rsync`.

## Usage

### Nightly updates (Europe/Amsterdam)

At 02:00 the publication workflow checks the Noble PHP package index. If the
selected package versions changed, the build starts no earlier than 02:15.
The package fingerprint invalidates the PHP installation layer. A push to
`main` or a manual run on `main` always builds. Scheduling can be delayed.

On the ARC host, install `ops/nightly.py` as `nightly/nightly.py` in the
private release directory alongside `values.yaml` (JSON), `kubeconfig`,
`kubectl` and the pinned Helm chart. Add `ops/cron` to the owner's crontab.
Host scripts are installed manually; the timer never downloads scripts.

At 03:00 the host checks the five latest successful main publications for a
digest recorded by the current main commit. A new image must pass an isolated
PHP, Composer, Playwright and Docker check. At 03:15 the host rechecks the
digest and configuration, drains for up to five minutes, updates both image
references and checks runner readiness. A late publication waits until the
next night. Check `nightly/update.log` and the Actions runs for errors.

On failure the updater restores the previous Helm revision and values.
Cron retries interrupted recovery every five minutes. After investigating a
rejected deployment, move `nightly/failed.json` aside to retry that digest.
To disable updates, remove the prepare and deploy entries, retaining recovery
until `nightly/pending.json` is absent. Never edit the release during rollout.

### Local build

1.  **Build the Docker image:**
    ```bash
    docker build -t brixion-github-runner .
    ```

2.  **Run the container:**
    Follow the GitHub documentation for [running self-hosted runners in a container](https://docs.github.com/en/actions/hosting-your-own-runners/managing-self-hosted-runners/running-self-hosted-runners-in-a-container). You will need to provide your repository/organization URL and a personal access token (PAT) to register the runner.
