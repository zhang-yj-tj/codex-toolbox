"""Read explicitly public repositories using the shared Gogs account's origin."""
import base64
from html.parser import HTMLParser
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

from .legacy import ORIGIN, USERNAME
from .remote import NoRedirect, git, slug


VIEWS = {'metadata', 'tree', 'contents', 'readme', 'branches', 'commits', 'releases'}
MAX_REPORTED_BYTES = 256 * 1024 * 1024
MAX_REPOSITORY_BYTES = 128 * 1024 * 1024
MAX_TREE_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 1024 * 1024
SHA = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')


class Profile(HTMLParser):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.names = []
        self.pages = set()
        self.list_found = False
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        if tag == 'div':
            if self.depth:
                self.depth += 1
            elif {'repository', 'list'}.issubset(classes):
                self.list_found = True
                self.depth = 1
        if tag != 'a':
            return
        href = attrs.get('href') or ''
        if self.depth and 'name' in classes:
            match = re.fullmatch(r'/([^/]+)/([^/]+)', href)
            if not match or match[1].casefold() != self.owner.casefold():
                raise ValueError('PUBLIC_REPOSITORY_IDENTITY_UNVERIFIED: unexpected repository link')
            self.names.append(slug(match[1]) + '/' + slug(match[2]))
        # Extract numbers only. Never follow a server-supplied destination.
        link = urlsplit(href)
        if not link.scheme and not link.netloc and link.path in ('', '/' + self.owner):
            for number in parse_qs(link.query).get('page', []):
                if re.fullmatch('[0-9]{1,8}', number):
                    self.pages.add(int(number))

    def handle_endtag(self, tag):
        if tag == 'div' and self.depth:
            self.depth -= 1


def list_public(owner):
    owner = slug(owner)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    repositories = []
    seen = set()
    for page in range(1, 101):
        url = ORIGIN + '/' + owner + ('?page=' + str(page) if page > 1 else '')
        try:
            with opener.open(url, timeout=20) as response:
                data = response.read(2 * 1024 * 1024 + 1)
            if len(data) > 2 * 1024 * 1024:
                raise ValueError('PUBLIC_PROFILE_TOO_LARGE')
            profile = Profile(owner)
            profile.feed(data.decode('utf-8'))
            profile.close()
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise ValueError('API_TOKEN_REQUIRED: anonymous profile access requires authentication') from None
            if error.code == 403:
                raise ValueError('PERMISSION_DENIED: anonymous profile access was refused') from None
            if error.code == 404:
                raise ValueError('PUBLIC_PROFILE_NOT_FOUND_OR_PRIVATE') from None
            raise ValueError('PUBLIC_PROFILE_HTTP_' + str(error.code)) from None
        except OSError:
            raise ValueError('API_UNAVAILABLE: public Gogs profile unavailable') from None
        except UnicodeDecodeError:
            raise ValueError('PUBLIC_PROFILE_INVALID_RESPONSE') from None
        if not profile.list_found or profile.depth or (page > 1 and not profile.names):
            raise ValueError('PUBLIC_PROFILE_UNVERIFIED: repository list unavailable')
        for full_name in profile.names:
            if full_name.casefold() in seen:
                raise ValueError('PAGINATION_LOOP: public inventory changed or repeated')
            seen.add(full_name.casefold())
            repositories.append({'full_name': full_name, 'name': full_name.split('/')[1],
                                 'private': False, 'html_url': ORIGIN + '/' + full_name})
        if not any(number > page for number in profile.pages):
            return {'repositories': repositories, 'visibility': 'public', 'complete_inventory': False,
                    'owner': owner, 'transport': 'gogs-public-profile'}
    raise ValueError('PAGINATION_LIMIT: public repository list incomplete')


def read_public(client, owner, name, view, revision, path):
    if client.provider != 'gogs' or client.origin != ORIGIN or client.account['login'] != USERNAME:
        raise ValueError('API_TOKEN_REQUIRED: shared marketplace login does not match its configured Gogs origin')
    expected = slug(owner) + '/' + slug(name)
    # The legacy Client sends no Authorization on API GETs. Establish public
    # visibility with the repository API before fetching any Git objects.
    metadata = client.repository(owner, name)
    if metadata is None:
        raise ValueError('PUBLIC_REPOSITORY_NOT_FOUND_OR_PRIVATE: anonymous metadata is unavailable')
    if not isinstance(metadata, dict) or metadata.get('full_name') != expected:
        raise ValueError('PUBLIC_REPOSITORY_IDENTITY_UNVERIFIED: unexpected metadata response')
    if metadata.get('private') is not False:
        raise ValueError('API_TOKEN_REQUIRED: public visibility was not established; private repositories require a token')
    if view == 'metadata':
        return metadata
    if view == 'releases':
        return client.pages('/repos/' + expected + '/releases')
    url = client.git_url(owner, name)
    if view == 'branches':
        with tempfile.TemporaryDirectory(prefix='publisher-public-refs-') as temporary:
            advertised = git(Path(temporary), 'ls-remote', '--heads', url, timeout=25, anonymous=True)
        branches = []
        for line in advertised.decode('utf-8').splitlines():
            sha, _, branch = line.partition('\trefs/heads/')
            if not SHA.fullmatch(sha) or not branch or len(branch) > 1024:
                raise ValueError('PUBLIC_GIT_INVALID_RESPONSE: unexpected branch reference')
            branches.append({'name': branch, 'commit': {'sha': sha}})
        return branches
    if type(metadata.get('size')) is not int or not 0 <= metadata['size'] <= MAX_REPORTED_BYTES:
        raise ValueError('PUBLIC_REPOSITORY_SIZE_UNSUPPORTED: anonymous Git fetch requires a bounded reported repository size')
    if metadata.get('empty') is True:
        raise ValueError('PUBLIC_REPOSITORY_NO_REF: repository is empty')

    revision = revision or 'HEAD'
    if revision == 'HEAD':
        revision = metadata.get('default_branch')
        if not isinstance(revision, str) or not revision:
            raise ValueError('PUBLIC_REPOSITORY_NO_REF: no default branch was advertised')
        revision = 'refs/heads/' + revision
    if not isinstance(revision, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./@-]{0,199}', revision):
        raise ValueError('Invalid bounded Git ref')
    if ('..' in revision or revision.endswith(('/', '.', '.lock')) or
            any(not part or part.startswith('.') or part.endswith('.lock') for part in revision.split('/'))):
        raise ValueError('Invalid bounded Git ref')
    if path.startswith('/') or '\\' in path or any(ord(c) < 32 for c in path):
        raise ValueError('Invalid repository path')
    path = path.rstrip('/')
    if path and any(part in ('', '.', '..') for part in path.split('/')):
        raise ValueError('Invalid repository path')

    with tempfile.TemporaryDirectory(prefix='publisher-public-read-') as temporary:
        repo = Path(temporary)
        git(repo, 'init', '--bare', '--template=')
        selected, expected_sha = resolve_ref(repo, url, revision)
        try:
            depth = 101 if view == 'commits' else 1
            git(repo, 'fetch', '--depth=' + str(depth), '--no-tags', '--no-recurse-submodules', '--no-auto-gc',
                url, selected + ':refs/publisher/read', timeout=60, anonymous=True)
        except ValueError as exc:
            raise ValueError('PUBLIC_GIT_FETCH_FAILED: check public ref accessibility, repository size or network; saved credentials were preserved') from exc
        if sum(file.stat().st_size for file in (repo / 'objects').rglob('*') if file.is_file()) > MAX_REPOSITORY_BYTES:
            raise ValueError('PUBLIC_REPOSITORY_SIZE_UNSUPPORTED: fetched objects exceed the temporary read limit')
        actual = git(repo, 'rev-parse', '--verify', 'refs/publisher/read').decode().strip()
        if actual != expected_sha:
            raise ValueError('PUBLIC_REPOSITORY_REF_CHANGED: retry the requested ref after inspecting its current commit')
        commit = git(repo, 'rev-parse', '--verify', 'refs/publisher/read^{commit}').decode().strip()
        tree = git(repo, 'rev-parse', '--verify', 'refs/publisher/read^{tree}').decode().strip()
        if not SHA.fullmatch(commit) or not SHA.fullmatch(tree):
            raise ValueError('PUBLIC_GIT_INVALID_RESPONSE: unexpected object identity')
        if view == 'commits':
            history = git(repo, 'log', '-101', '--format=%H%x09%cI%x09%s', commit, '--')
            rows = []
            for line in history.decode('utf-8', 'replace').split('\n'):
                if not line:
                    continue
                fields = line.split('\t', 2)
                if len(fields) != 3 or not SHA.fullmatch(fields[0]):
                    raise ValueError('PUBLIC_GIT_INVALID_RESPONSE: unexpected commit')
                rows.append({'sha': fields[0], 'committed_at': fields[1], 'subject': fields[2][:1024]})
            return {'commits': rows[:100], 'truncated': len(rows) > 100, 'ref': revision,
                    'commit_sha': commit, 'transport': 'gogs-public-git'}
        entries = read_tree(repo, tree)
        if view == 'tree':
            return {'sha': tree, 'tree': entries, 'truncated': False, 'commit_sha': commit,
                    'ref': revision, 'transport': 'gogs-public-git'}
        if view == 'readme':
            readme = next((entry for entry in entries
                           if entry['path'].casefold() == 'readme.md' and entry['mode'] in ('100644', '100755')), None)
            if readme is None:
                readme = next((entry for entry in entries
                               if '/' not in entry['path'] and
                               re.fullmatch(r'readme(?:\.[a-z0-9]+)?', entry['path'], re.I) and
                               entry['mode'] in ('100644', '100755')), None)
            data = read_blob(repo, readme, 128 * 1024) if readme else b''
            try:
                text = data.decode('utf-8')[:50000]
            except UnicodeDecodeError:
                raise ValueError('README_UNINSPECTABLE') from None
            return {'text': text, 'commit_sha': commit, 'ref': revision, 'transport': 'gogs-public-git'}
        return contents(repo, entries, path, commit, revision)


def resolve_ref(repo, url, revision):
    if SHA.fullmatch(revision):
        return revision, revision
    if revision.startswith(('refs/heads/', 'refs/tags/')):
        candidates = [revision]
    elif revision.startswith('refs/'):
        raise ValueError('Invalid public Git ref; use a branch, tag or complete commit SHA')
    else:
        candidates = ['refs/heads/' + revision, 'refs/tags/' + revision]
    try:
        advertised = git(repo, 'ls-remote', '--refs', url, *candidates, timeout=25, anonymous=True).decode()
    except ValueError as exc:
        raise ValueError('PUBLIC_GIT_UNAVAILABLE: cannot read public refs; check network or public Git access') from exc
    refs = {}
    for line in advertised.splitlines():
        sha, sep, name = line.partition('\t')
        if not sep or not SHA.fullmatch(sha) or name not in candidates:
            raise ValueError('PUBLIC_GIT_INVALID_RESPONSE: unexpected advertised ref')
        refs[name] = sha
    for candidate in candidates:
        if candidate in refs:
            return candidate, refs[candidate]
    raise ValueError('PUBLIC_REPOSITORY_REF_NOT_FOUND: requested branch or tag was not advertised')


def read_tree(repo, tree):
    data = git(repo, 'ls-tree', '-r', '-t', '-l', '-z', '--full-tree', tree)
    if len(data) > MAX_TREE_BYTES:
        raise ValueError('PUBLIC_REPOSITORY_TREE_TOO_LARGE: complete tree exceeds response limit')
    entries = []
    try:
        for record in data.split(b'\0'):
            if not record:
                continue
            header, raw_path = record.split(b'\t', 1)
            mode, kind, sha, size = header.decode('ascii').split()
            entry = {'path': raw_path.decode('utf-8'), 'mode': mode, 'type': kind, 'sha': sha}
            if size != '-':
                entry['size'] = int(size)
            if not SHA.fullmatch(sha) or kind not in ('blob', 'tree', 'commit'):
                raise ValueError('Unexpected Git tree object')
            entries.append(entry)
    except (ValueError, UnicodeDecodeError):
        raise ValueError('PUBLIC_GIT_INVALID_RESPONSE: invalid tree entry or unsupported path encoding') from None
    return entries


def read_blob(repo, entry, maximum):
    if entry.get('size', maximum + 1) > maximum:
        raise ValueError('PUBLIC_REPOSITORY_FILE_TOO_LARGE: content exceeds read limit')
    data = git(repo, 'cat-file', 'blob', entry['sha'])
    if len(data) != entry['size']:
        raise ValueError('PUBLIC_GIT_INVALID_RESPONSE: blob size mismatch')
    return data


def contents(repo, entries, path, commit, revision):
    def describe(entry):
        kind = {'040000': 'dir', '120000': 'symlink', '160000': 'submodule'}.get(entry['mode'], 'file')
        return {'name': entry['path'].rsplit('/', 1)[-1], 'path': entry['path'],
                'sha': entry['sha'], 'type': kind, 'size': entry.get('size', 0),
                'commit_sha': commit, 'ref': revision, 'transport': 'gogs-public-git'}

    if path:
        entry = next((entry for entry in entries if entry['path'] == path), None)
        if entry is None:
            raise ValueError('PUBLIC_REPOSITORY_PATH_NOT_FOUND: path is absent at the requested ref')
        value = describe(entry)
        if value['type'] != 'dir':
            if value['type'] == 'file':
                blob = read_blob(repo, entry, MAX_FILE_BYTES)
                value.update(encoding='base64', content=base64.b64encode(blob).decode('ascii'))
            return value
    prefix = path + '/' if path else ''
    return [describe(entry) for entry in entries
            if entry['path'].startswith(prefix) and '/' not in entry['path'][len(prefix):] and entry['path'] != path]
