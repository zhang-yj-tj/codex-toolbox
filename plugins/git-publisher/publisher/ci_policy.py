"""Conservative manual-only policy for standalone GitHub Actions CI workflows.

Only the bounded event declaration is edited. We intentionally reject YAML
forms we cannot inspect confidently with the standard library.
"""
import base64
import hashlib
import re
from pathlib import PurePosixPath

MANUAL_ONLY = 'manual_only'
ALLOW_AUTOMATIC = 'allow_automatic'
MANUAL_EVENTS = {'workflow_dispatch', 'workflow_call'}
KEY = re.compile(r'''^(?P<key>[A-Za-z0-9_.-]+|'[A-Za-z0-9_.-]+'|"[A-Za-z0-9_.-]+")\s*:(?=\s|$)\s*(?P<value>.*)$''')
CI_WORDS = re.compile(r'\b(?:ci|continuous integration|tests?|testing|lint(?:ing)?|checks?|validate|validation|verify|verification|build|typecheck|unit|integration|quality|format(?:ting)?)\b', re.I)
PROTECTED_WORDS = re.compile(r'\b(?:release|publish|deployment|deploy|security|codeql|dependabot|dependency review|scorecard|secret scan(?:ning)?|supply chain|sign(?:ing)?|attest(?:ation)?|container publish|nightly release)\b', re.I)
PROTECTED_CONTENT = re.compile(r'''(?im)^\s*(?:[- ]*uses:\s*[^\r\n]*(?:codeql|dependency-review|scorecard|secret-scanning|security-scan|trivy|snyk|gitleaks|deploy|publish|release|attest|sign|build-push-action)[^\r\n]*@|(?:contents|packages|id-token|deployments|security-events|attestations):\s*write\b|permissions:\s*(?:write-all|\{)|environment\s*:)|\b(?:gh\s+release|docker\s+push|npm\s+(?:publish|audit)|twine\s+upload|pip-audit|cargo\s+audit|govulncheck|bandit|semgrep|kubectl|helm\s+(?:install|upgrade)|terraform\s+apply|make\s+(?:deploy|publish|release)|[\w./-]*(?:deploy|publish|release|security-scan)\.(?:sh|ps1|py|bat|cmd))\b''')
PROTECTED_COMMAND = re.compile(r'\b(?:deploy|publish|dotnet\s+nuget\s+push|git\s+push)\b', re.I)
CI_COMMANDS = re.compile(r'\b(?:pytest|unittest|go\s+test|npm\s+(?:run\s+)?(?:test|lint|build|typecheck)|pnpm\s+(?:test|lint|build)|yarn\s+(?:test|lint|build)|cargo\s+(?:test|check|build|clippy)|dotnet\s+(?:test|build)|mvn\s+(?:test|verify)|gradle\s+(?:test|check)|ruff\s+check|flake8|eslint|mypy|make\s+(?:test|check|lint|build))\b', re.I)
MAX_WORKFLOW_SIZE = 2 * 1024 * 1024


def policy(entry):
    value = entry.get('ci_policy', MANUAL_ONLY)
    if value not in (MANUAL_ONLY, ALLOW_AUTOMATIC):
        raise ValueError('CI_POLICY_INVALID: inspect the saved project setting')
    return value


def workflow_path(path):
    parts = PurePosixPath(path).parts
    return len(parts) == 3 and parts[:2] == ('.github', 'workflows') and PurePosixPath(path).suffix.lower() in ('.yml', '.yaml')


class Unsupported(ValueError):
    pass


def uncomment(line):
    """Strip YAML comments outside simple quoted strings, retaining # in values."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote and (quote != '"' or not index or line[index - 1] != '\\'):
                quote = None
        elif char in ('"', "'"):
            quote = char
        elif char == '#' and (not index or line[index - 1].isspace()):
            return line[:index].rstrip()
    return line.rstrip()


def mapping(value):
    match = KEY.fullmatch(value)
    if not match:
        raise Unsupported('expected a simple YAML mapping key')
    return match['key'].strip('\'"'), match['value']


def sections(lines, start, end, indentation):
    """Identify direct mapping members, leaving each nested body intact."""
    result = {}
    for index in range(start, end):
        value = uncomment(lines[index].rstrip('\r\n'))
        if not value.strip():
            continue
        depth = len(value) - len(value.lstrip(' '))
        if depth < indentation or (depth == 0 and value in ('---', '...')):
            raise Unsupported('unexpected YAML document or indentation')
        if depth != indentation:
            if not result:
                raise Unsupported('unexpected nested YAML value')
            continue
        key, content = mapping(value[indentation:])
        if key in result:
            raise Unsupported('duplicate mapping key')
        if result:
            result[next(reversed(result))][1] = index
        result[key] = [index, end, content]
    return result


def direct_indent(lines, start, end):
    for index in range(start, end):
        value = uncomment(lines[index].rstrip('\r\n'))
        if value.strip():
            depth = len(value) - len(value.lstrip(' '))
            if not depth:
                raise Unsupported('expected an indented YAML event or job')
            return depth
    raise Unsupported('empty YAML declaration')


def event_name(value):
    value = value.strip()
    if value.startswith(('"', "'")) and value.endswith(value[0]):
        value = value[1:-1]
    if not re.fullmatch(r'[a-z][a-z0-9_]*', value):
        raise Unsupported('unsupported event name or YAML alias')
    return value


def events(lines, block):
    start, end, value = block
    if value:
        if any(uncomment(line.rstrip('\r\n')).strip() for line in lines[start + 1:end]):
            raise Unsupported('multiline event scalar or flow declaration')
        if value.startswith('[') and value.endswith(']'):
            names = [event_name(item) for item in value[1:-1].split(',')]
        else:
            names = [event_name(value)]
        members = {}
    else:
        indent = direct_indent(lines, start + 1, end)
        first = next(uncomment(line.rstrip('\r\n')).strip() for line in lines[start + 1:end] if uncomment(line.rstrip('\r\n')).strip())
        if first.startswith('- '):
            names = []
            for line in lines[start + 1:end]:
                item = uncomment(line.rstrip('\r\n'))
                if not item.strip():
                    continue
                if not item.startswith(' ' * indent + '- '):
                    raise Unsupported('unsupported block event sequence')
                names.append(event_name(item[indent + 2:]))
            members = {}
        else:
            members = sections(lines, start + 1, end, indent)
            names = [event_name(key) for key in members]
            for _, _, content in members.values():
                if content not in ('', '{}', 'null', '~'):
                    raise Unsupported('unsupported event mapping or alias')
            # An anchor defined in a removed event might be consumed by a
            # retained event/jobs section. Refuse event aliases/anchors.
            for line in lines[start:end]:
                if re.search(r'(?:^|[\s:[,{])(?:[&*][A-Za-z0-9_-]+|<<\s*:)', uncomment(line)):
                    raise Unsupported('event anchors and aliases require inspection')
    if not names or len(names) != len(set(names)):
        raise Unsupported('empty or duplicated workflow events')
    return names, members


def words(value):
    return re.sub(r'[_./-]+', ' ', value)


def private_named_workflow(source):
    """A privacy-like filename must contain a recognizable workflow, not data."""
    lines = source.splitlines(keepends=True)
    top = sections(lines, 0, len(lines), 0)
    if not {'on','jobs'} <= set(top) or set(top)-{'name','run-name','on','permissions','env','defaults','concurrency','jobs'}:
        raise Unsupported('privacy-sensitive filename requires an inspectable Actions workflow')
    events(lines,top['on'])
    start,end,content=top['jobs']
    if content:
        raise Unsupported('privacy-sensitive workflow requires a block jobs mapping')
    jobs=sections(lines,start+1,end,direct_indent(lines,start+1,end))
    for begin,finish,value in jobs.values():
        if value:
            raise Unsupported('privacy-sensitive workflow has an opaque job definition')
        job=sections(lines,begin+1,finish,direct_indent(lines,begin+1,finish))
        if not {'runs-on','uses'} & set(job):
            raise Unsupported('privacy-sensitive filename requires an actual workflow job')


def rewrite_workflow(path, source):
    """Return text and a safe report, including only recognized event names."""
    if len(source.encode('utf-8')) > MAX_WORKFLOW_SIZE:
        raise Unsupported('workflow exceeds the inspection limit')
    lines = source.splitlines(keepends=True)
    if lines and lines[0].startswith('\ufeff'):
        raise Unsupported('workflow UTF-8 BOM requires inspection')
    if any(re.match(r'^\s*\t', line) for line in lines):
        raise Unsupported('tab-indented YAML requires inspection')
    top = sections(lines, 0, len(lines), 0)
    if 'on' not in top:
        raise Unsupported('no inspectable top-level on declaration')
    names, members = events(lines, top['on'])
    automatic = [name for name in names if name not in MANUAL_EVENTS]
    result = {'path': path, 'events_before': names, 'events_after': names, 'automatic_events': automatic}
    if not automatic:
        return source, {**result, 'state': 'manual_or_reusable'}
    if 'jobs' not in top or top['jobs'][2]:
        raise Unsupported('jobs must use an inspectable block mapping')
    job_start, job_end, _ = top['jobs']
    jobs = sections(lines, job_start + 1, job_end, direct_indent(lines, job_start + 1, job_end))
    if any(re.search(r'(?:^|[\s:[,{])(?:[&*][A-Za-z0-9_-]+|<<\s*:)', uncomment(line)) for line in lines[job_start:job_end]):
        raise Unsupported('job anchors and aliases require inspection')
    if any(value not in ('', '{}') for _, _, value in jobs.values()):
        raise Unsupported('jobs must have inspectable block definitions')
    identifiers = words(PurePosixPath(path).stem + ' ' + top.get('name', [None, None, ''])[2])
    ci_jobs = [key for key in jobs if CI_WORDS.search(words(key)) and not PROTECTED_WORDS.search(words(key))]
    protected_jobs = [key for key in jobs if PROTECTED_WORDS.search(words(key))]
    ci_named = bool(CI_WORDS.search(identifiers))
    specifically_ci_named = bool(CI_WORDS.search(words(PurePosixPath(path).stem)) and not PROTECTED_WORDS.search(words(PurePosixPath(path).stem)) or re.search(r'\bci\b|continuous integration', identifiers, re.I))
    ci_identity = bool(ci_named or ci_jobs)
    protected_identity = bool(PROTECTED_WORDS.search(identifiers) or protected_jobs)
    protected_event = bool(set(names) & {'release', 'deployment', 'deployment_status', 'registry_package', 'security_advisory', 'package', 'deployment_protection_rule'})
    job_text='\n'.join(uncomment(line) for line in lines[job_start:job_end])
    protected_body = bool(PROTECTED_CONTENT.search(source) or PROTECTED_COMMAND.search(job_text))
    if protected_identity or protected_event or protected_body:
        # A named release/deploy/security workflow often contains tests as a
        # prerequisite; a separately named CI job makes mixed intent unclear.
        if ci_identity and (not protected_identity and not protected_event or ci_jobs and protected_jobs or specifically_ci_named and protected_identity):
            raise Unsupported('mixed CI and release/deployment/security responsibilities; inspect and split if needed')
        if protected_identity or protected_event:
            return source, {**result, 'state': 'preserved_protected'}
        raise Unsupported('possible release/deployment/security operations; inspect workflow purpose')
    if not ci_identity:
        raise Unsupported('automatic workflow purpose is ambiguous; inspect workflow and job names')
    if any(key not in ci_jobs and not CI_COMMANDS.search(''.join(lines[begin:finish])) for key,(begin,finish,_) in jobs.items()):
        raise Unsupported('additional jobs have an ambiguous purpose; inspect their responsibilities first')
    if any(re.search(r'(?m)^\s+uses:\s*[^\n]*\.github/workflows/', ''.join(lines[begin:finish])) for begin, finish, _ in jobs.values()):
        raise Unsupported('job calls an external/reusable workflow; inspect its responsibilities first')
    start, end, _ = top['on']
    newline = '\r\n' if lines[start].endswith('\r\n') else '\n'
    retained = [name for name in names if name in MANUAL_EVENTS]
    if 'workflow_dispatch' not in retained:
        retained.append('workflow_dispatch')
    replacement = ['on:' + newline]
    if members:
        indent = direct_indent(lines, start + 1, end)
        for name in retained:
            if name in members:
                begin, finish, _ = members[name]
                replacement.extend(lines[begin:finish])
            else:
                replacement.append(' ' * indent + name + ':' + newline)
    else:
        replacement.extend('  ' + name + ':' + newline for name in retained)
    # An unterminated manual member moved before an injected item must retain
    # its line break (and therefore its YAML structure).
    replacement = [line if line.endswith(('\n', '\r')) else line + newline for line in replacement]
    updated = ''.join(lines[:start] + replacement + lines[end:])
    return updated, {**result, 'state': 'changed', 'events_after': retained, 'automatic_events': []}


def inspect_workflows(files, mode=MANUAL_ONLY, rewrite=False):
    """Return deterministic evidence; refusing unknown forms is a technical gate."""
    report = {'mode': policy({'ci_policy': mode}), 'workflows': [], 'blocked': []}
    if mode == ALLOW_AUTOMATIC:
        return report
    updates = {}
    for path, source in sorted(files.items()):
        if not workflow_path(path):
            continue
        try:
            revised, item = rewrite_workflow(path, source)
            if item['state'] == 'changed' and not rewrite:
                report['blocked'].append({'path': path, 'reason': 'standalone CI still has automatic events'})
                item = {**item,'state':'needs_rewrite','proposed_events':item['events_after'],'events_after':item['events_before'],'automatic_events':[event for event in item['events_before'] if event not in MANUAL_EVENTS]}
            report['workflows'].append(item)
            if rewrite:
                updates[path] = revised
        except Unsupported as error:
            report['blocked'].append({'path': path, 'reason': str(error)})
    if rewrite and not report['blocked']:
        files.update(updates)
    elif rewrite:
        for item in report['workflows']:
            if item['state']=='changed':
                item.update(state='needs_rewrite',proposed_events=item['events_after'],events_after=item['events_before'],automatic_events=[event for event in item['events_before'] if event not in MANUAL_EVENTS])
    return report


def require_compliant(report):
    if report['blocked']:
        details = '; '.join(item['path'] + ': ' + item['reason'] for item in report['blocked'][:10])
        raise ValueError('CI_POLICY_BLOCKED: ' + details)
    return report


def read_git_workflows(repo, commit):
    """Read the actual frozen tree, with no checkout or arbitrary file reads."""
    from .remote import git
    files = {}
    entries = git(repo, 'ls-tree', '-rz', commit, '--', '.github/workflows').split(b'\0')
    for entry in filter(None, entries):
        metadata, raw_path = entry.split(b'\t', 1)
        path = raw_path.decode('utf-8')
        if not workflow_path(path):
            continue
        mode, kind, sha = metadata.decode('ascii').split()
        if mode not in ('100644', '100755') or kind != 'blob':
            raise ValueError('CI_POLICY_BLOCKED: ' + path + ': workflow is not a regular file')
        if int(git(repo, 'cat-file', '-s', sha)) > MAX_WORKFLOW_SIZE:
            raise ValueError('CI_POLICY_BLOCKED: ' + path + ': workflow exceeds inspection limit')
        try:
            files[path] = git(repo, 'cat-file', 'blob', sha).decode('utf-8')
        except UnicodeDecodeError:
            raise ValueError('CI_POLICY_BLOCKED: ' + path + ': workflow is not UTF-8') from None
    return files


def audit_commit(repo, commit, mode=MANUAL_ONLY):
    return require_compliant(inspect_workflows(read_git_workflows(repo, commit) if mode == MANUAL_ONLY else {}, mode))


def managed_policy(store, origin, owner, repository):
    """Match only publisher-managed destinations, never infer from repo files."""
    from .marketplace import MARKET_TARGETS
    def matches(target):
        return target.get('owner', '').casefold() == owner.casefold() and target.get('name', '').casefold() == repository.casefold()
    if matches(MARKET_TARGETS.get(origin, {})) or matches(store.load('marketplace-targets', {}).get(origin, {})):
        return MANUAL_ONLY
    modes = [policy(project) for project in store.load('projects', {'projects': {}})['projects'].values()
             if any(target.get('origin') == origin and matches(target) for target in project['targets'])]
    return MANUAL_ONLY if MANUAL_ONLY in modes else ALLOW_AUTOMATIC if modes else None


def commit_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{40}', value):
        raise ValueError('CI_POLICY_PR_UNVERIFIED: expected a complete GitHub object SHA')
    return value


def pr_snapshot(pr, expected_head):
    try:
        head = commit_sha(pr['head']['sha'])
        base = commit_sha(pr['base']['sha'])
        candidate = commit_sha(pr['merge_commit_sha'])
        branch = pr['base']['ref']
    except (TypeError, KeyError):
        raise ValueError('CI_POLICY_PR_UNVERIFIED: missing test merge or base/head identity') from None
    if head != expected_head or pr.get('state') != 'open' or pr.get('mergeable') is not True or not isinstance(branch, str) or not branch:
        raise ValueError('CI_POLICY_PR_UNVERIFIED: refresh the actual mergeable PR and its base/head')
    if pr.get('draft') is True or pr.get('mergeable_state') != 'clean':
        raise ValueError('CI_POLICY_PR_UNVERIFIED: PR protection or merge readiness is unresolved')
    return {'head': head, 'base': base, 'candidate': candidate, 'branch': branch}


def github_workflows(client, repository_path, snapshot):
    """Inspect the actual test merge tree, bound to its verified two parents."""
    candidate = snapshot['candidate']
    commit = client.request(repository_path + '/git/commits/' + candidate)
    try:
        if commit['sha'] != candidate or [parent['sha'] for parent in commit['parents']] != [snapshot['base'], snapshot['head']]:
            raise ValueError('CI_POLICY_PR_UNVERIFIED: test merge parents differ from actual base/head')
        root = commit_sha(commit['tree']['sha'])
    except (KeyError, TypeError):
        raise ValueError('CI_POLICY_PR_UNVERIFIED: test merge commit metadata is incomplete') from None

    def tree(sha):
        result = client.request(repository_path + '/git/trees/' + commit_sha(sha))
        if not isinstance(result, dict) or result.get('sha') != sha or result.get('truncated') is not False or not isinstance(result.get('tree'), list):
            raise ValueError('CI_POLICY_PR_UNVERIFIED: incomplete or unbound GitHub tree')
        items = result['tree']
        if any(not isinstance(item, dict) or not isinstance(item.get('path'), str) for item in items):
            raise ValueError('CI_POLICY_PR_UNVERIFIED: malformed GitHub tree entry')
        entries = {item['path']: item for item in items}
        if len(entries) != len(items):
            raise ValueError('CI_POLICY_PR_UNVERIFIED: duplicate GitHub tree entries')
        return entries

    directory = tree(root)
    for name in ('.github', 'workflows'):
        item = directory.get(name)
        if item is None:
            return {}
        if item.get('type') != 'tree' or item.get('mode') != '040000':
            raise ValueError('CI_POLICY_PR_UNVERIFIED: workflow directory is not a regular tree')
        directory = tree(item.get('sha'))
    files = {}
    for name, item in directory.items():
        path = '.github/workflows/' + name
        if not workflow_path(path):
            continue
        if item.get('type') != 'blob' or item.get('mode') not in ('100644', '100755'):
            raise ValueError('CI_POLICY_BLOCKED: ' + path + ': workflow is not a regular file')
        sha = commit_sha(item.get('sha'))
        blob = client.request(repository_path + '/git/blobs/' + sha)
        try:
            if blob['sha'] != sha or blob['encoding'] != 'base64' or not 0 <= blob['size'] <= MAX_WORKFLOW_SIZE:
                raise ValueError('bad blob metadata')
            data = base64.b64decode(''.join(blob['content'].split()), validate=True)
            if len(data) != blob['size'] or hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest() != sha:
                raise ValueError('bad blob identity')
            files[path] = data.decode('utf-8')
        except (KeyError, TypeError, ValueError, UnicodeDecodeError):
            raise ValueError('CI_POLICY_PR_UNVERIFIED: ' + path + ': workflow blob could not be verified') from None
    return files
