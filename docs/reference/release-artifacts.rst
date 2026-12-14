###################
 Release artifacts
###################

A maintainer runs the `pre-release workflow <https://github.com/pypa/virtualenv/actions/workflows/pre-release.yaml>`_,
which writes the changelog, commits the release and pushes the version tag. That tag starts the `release workflow
<https://github.com/pypa/virtualenv/actions/workflows/release.yaml>`_, which builds and publishes every file below.
``{version}`` stands for the release version, such as ``21.10.0``. :doc:`../how-to/verify-release` shows how to check
each file, and :ref:`release-integrity` explains what the checks prove.

*******
 Files
*******

.. list-table::
    :header-rows: 1

    - - File
      - Where
      - Contents
    - - ``virtualenv-{version}-py3-none-any.whl``
      - `PyPI <https://pypi.org/project/virtualenv/>`_
      - the package, with its CycloneDX SBOM under ``.dist-info/sboms``
    - - ``virtualenv-{version}.tar.gz``
      - PyPI
      - the source distribution
    - - ``virtualenv.pyz``
      - `GitHub release <https://github.com/pypa/virtualenv/releases>`_
      - the zipapp: virtualenv and its runtime dependencies for every supported Python, with its own SBOM at the archive
        root
    - - ``virtualenv.pyz.intoto.jsonl``
      - GitHub release
      - the Sigstore bundle holding the zipapp's SLSA provenance
    - - ``virtualenv.pyz.cdx.json``
      - GitHub release
      - the zipapp's CycloneDX SBOM, the same file the zipapp carries
    - - ``virtualenv.cdx.json``
      - GitHub release
      - the wheel's CycloneDX SBOM, the same file the wheel carries
    - - ``virtualenv.spdx.json``
      - GitHub release
      - the wheel's SBOM rendered as SPDX 2.3
    - - ``virtualenv.pyz``
      - ``https://bootstrap.pypa.io/virtualenv.pyz``
      - the latest release's zipapp
    - - ``virtualenv.pyz`` for Python ``{x.y}``
      - ``https://bootstrap.pypa.io/virtualenv/{x.y}/virtualenv.pyz``
      - the zipapp for Python ``{x.y}``

The bootstrap copies come from the ``public`` directory of `pypa/get-virtualenv
<https://github.com/pypa/get-virtualenv>`_, which the release workflow updates, and can trail the latest release.
Releases published before an asset existed do not have it; ``gh release view {version} --repo pypa/virtualenv`` lists
what a release carries. Releases from 21.11.0 on are immutable; GitHub rejects changes to their tag and assets after
publication.

**************
 Attestations
**************

.. list-table::
    :header-rows: 1

    - - Attestation
      - Subject
      - Stored at
    - - PyPI publish attestation (`PEP 740 <https://peps.python.org/pep-0740/>`_), predicate
        ``https://docs.pypi.org/attestations/publish/v1``
      - wheel, sdist
      - ``https://pypi.org/integrity/virtualenv/{version}/{file}/provenance``
    - - SLSA provenance, predicate ``https://slsa.dev/provenance/v1``
      - ``virtualenv.pyz``
      - GitHub attestations API and ``virtualenv.pyz.intoto.jsonl``
    - - CycloneDX SBOM, predicate ``https://cyclonedx.org/bom``
      - wheel, sdist
      - GitHub attestations API, predicate equal to ``virtualenv.cdx.json``
    - - SPDX SBOM, predicate ``https://spdx.dev/Document/v2.3``
      - wheel, sdist
      - GitHub attestations API, predicate equal to ``virtualenv.spdx.json``
    - - CycloneDX SBOM, predicate ``https://cyclonedx.org/bom``
      - ``virtualenv.pyz``
      - GitHub attestations API, predicate equal to ``virtualenv.pyz.cdx.json``
    - - GitHub release attestation, predicate ``https://in-toto.io/attestation/release/v0.2``
      - the tag's commit and every GitHub release asset, from 21.11.0 on
      - GitHub attestations API, read by ``gh release verify``

The release workflow signs every attestation except the last through `Sigstore <https://www.sigstore.dev>`_ with the
identity ``https://github.com/pypa/virtualenv/.github/workflows/release.yaml@refs/tags/{version}``. GitHub signs the
release attestation when it publishes an immutable release, with the identity ``https://dotcom.releases.github.com``.

*******
 SBOMs
*******

Wheel SBOM
==========

- Format: CycloneDX 1.6 JSON.
- Location in the wheel: ``virtualenv-{version}.dist-info/sboms/virtualenv.cdx.json``, following `PEP 770
  <https://peps.python.org/pep-0770/>`_. Installers copy it into the installed ``.dist-info`` directory. The sdist does
  not carry one.
- Components: every wheel bundled under ``virtualenv/seed/wheels/embed``, with its SHA-256, license, the packages it
  vendors, and a ``virtualenv:seeded-for-python`` property per Python version that receives it; plus the runtime
  dependencies declared in the wheel metadata, without versions, since the installer resolves those.
- Licenses: a component whose metadata has a ``License-Expression`` carries that SPDX expression. Otherwise it lists its
  ``License`` field and ``License ::`` classifier names as declared, plus the SPDX ids they map to as concluded when
  each name maps to a single SPDX license.
- Build record: the Python version and build backend packages that produced the wheel, the source commit, and the
  ``SOURCE_DATE_EPOCH`` used for timestamps. Releases up to 21.10.0 also recorded the operating system, architecture and
  interpreter build of the build machine.
- First release carrying it: 21.8.1.

SPDX rendering
==============

``virtualenv.spdx.json`` is the wheel SBOM rendered as SPDX 2.3 JSON for tools that read only SPDX. It keeps the
packages, SHA-256 hashes, declared and concluded licenses, purls and the containment, dependency and build tool
relationships. It leaves out the per-file hashes, because SPDX 2.3 requires a SHA-1 for every file and wheel ``RECORD``
files hold SHA-256, and the build record, which SPDX 2.3 has no field for. Its document namespace ends in the CycloneDX
serial number, so both documents name the same build.

Zipapp SBOM
===========

- Format: CycloneDX 1.6 JSON, at ``virtualenv.pyz.cdx.json`` in the zipapp's root and as a release asset.
- Root component: ``pkg:generic/virtualenv.pyz@{version}``.
- Components: virtualenv, with a SHA-256 per file and the embedded ``pip`` and ``setuptools`` wheels by purl and
  SHA-256; and each bundled distribution, such as ``filelock`` or ``platformdirs``, with its version, license, a
  ``virtualenv:loaded-for-python`` property per Python version that imports it, and a SHA-256 per file. Every file in
  the archive other than the SBOM appears in it.
- Licenses: recorded the same way as in the wheel SBOM.
- Build record: the Python version and packages of the environment that built the zipapp, and the ``SOURCE_DATE_EPOCH``
  used for timestamps. Packages installed from platform-specific wheels appear without their files, which differ per
  operating system and architecture.

***************************
 Embedded wheel advisories
***************************

Some older virtualenv releases embed ``pip`` 26.0.1 and ``setuptools`` 82.0.1 for Python 3.9. Both wheels have published
advisories. virtualenv 21.16.0 removed both wheels and requires Python 3.10 or later.

If a scanner blocks :pypi:`pre-commit` because of either wheel, upgrade virtualenv to 21.16.0 or later in the
environment that runs ``pre-commit``. Upgrading ``pip`` in a hook environment leaves the wheel inside virtualenv
unchanged.

***********************
 Build reproducibility
***********************

The release sets ``SOURCE_DATE_EPOCH`` to the commit time of the tag (``git log -1 --pretty=%ct``). Rebuilding the tag
with the same value reproduces the sdist byte for byte.

The wheel, whose SBOM `python-sbom <https://github.com/tox-dev/python-sbom>`_ writes, reproduces byte for byte on any
operating system and architecture when these inputs match the release:

- the source tree, as a git checkout of the tag, since the SBOM records the commit;
- ``SOURCE_DATE_EPOCH``;
- the Python patch version, which the SBOM records;
- the versions of the build backend and its dependencies, which the SBOM lists.

Any build frontend works, since the SBOM leaves out the installer metadata a frontend writes into the build environment.

Wheels up to 21.10.0 recorded the build machine in their SBOM, so a rebuild of those differs in the SBOM and in
``RECORD``, which holds the SBOM's hash.

Releases from 21.13.1 through 21.14.12 pin the build backend in ``tasks/release-requirements.txt`` at the tag. Later
releases keep the backend and its dependencies in `pylock.toml
<https://github.com/pypa/virtualenv/blob/main/pylock.toml>`_. The release selects their exact versions and SHA-256
hashes from that lock before building the wheel and sdist.

The zipapp, built by `tasks/make_zipapp.py <https://github.com/pypa/virtualenv/blob/main/tasks/make_zipapp.py>`_, needs
the same inputs, and its entries carry ``SOURCE_DATE_EPOCH`` as their timestamp and fixed permissions. The build takes
the distributions it bundles from `pylock.zipapp.toml
<https://github.com/pypa/virtualenv/blob/main/pylock.zipapp.toml>`_, a `PEP 751 <https://peps.python.org/pep-0751/>`_
lock that pins each wheel by SHA-256, and fails on a hash mismatch. A rebuild of a release from 21.11.0 on also needs
the versions of the tools that built it: the zipapp SBOM lists the packages of the build environment, and the wheel SBOM
inside the zipapp lists the backend that built that wheel. Releases from 21.13.1 through 21.14.12 pin those tools in
``tasks/release-requirements.txt`` at their tags; later releases use ``pylock.toml``.
