"""Collects names, colours and logos from AppxBox packages using partial downloads.
Usage:  python make_logos.py        (everything)
        python make_logos.py 5      (try 5 packages first)"""
import glob, hashlib, html, io, json, os, re, sys, time, zipfile
from urllib.parse import quote, unquote, urljoin
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

HOME = "https://appxbox.dankassassin368.com/browse/"
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "AppxBoxStore")
CATALOG = os.path.join(APP, "js", "catalog.js")
PACKAGE = re.compile(r"\.(appx|appxbundle|msix|msixbundle)$", re.I)
BLOCK = 65536
used = 0

class NoRanges(Exception):
    pass

def get(url, start=None, end=None):
    global used
    headers = {"User-Agent": "AppxBoxStore-logos/1.0"}
    if start is not None:
        headers["Range"] = "bytes=%d-%d" % (start, end)
    for attempt in range(1, 4):
        try:
            with urlopen(Request(url, headers=headers), timeout=60) as r:
                if start is not None and r.status != 206:
                    raise NoRanges()  # never fall back to a full download
                data = r.read()
                used += len(data)
                return data, r.headers
        except OSError as error:  # server errors and dropped connections
            if attempt == 3 or getattr(error, "code", 500) < 500:
                raise
            time.sleep(attempt * 3)

class Remote(io.RawIOBase):
    """A file on the server that only downloads the parts that get read."""
    def __init__(self, url):
        self.url, self.pos, self.blocks = url, 0, {}
        _, headers = get(url, 0, 0)
        self.size = int(headers["Content-Range"].split("/")[1])
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, offset, whence=0):
        self.pos = offset + [0, self.pos, self.size][whence]
        return self.pos
    def read(self, n=-1):
        end = self.size if n < 0 else min(self.size, self.pos + n)
        out = bytearray()
        while self.pos < end:
            i = self.pos // BLOCK
            if i not in self.blocks:
                self.blocks[i] = get(self.url, i * BLOCK, min(self.size, (i + 1) * BLOCK) - 1)[0]
            piece = self.blocks[i][self.pos - i * BLOCK:end - i * BLOCK]
            out += piece
            self.pos += len(piece)
        return bytes(out)

class Slice(Remote):
    """A package stored uncompressed inside a bundle."""
    def __init__(self, parent, start, size):
        self.parent, self.start, self.size, self.pos = parent, start, size, 0
    def read(self, n=-1):
        end = self.size if n < 0 else min(self.size, self.pos + n)
        self.parent.seek(self.start + self.pos)
        data = self.parent.read(max(0, end - self.pos))
        self.pos += len(data)
        return data

def packages(url):
    """The package itself, or the packages inside a bundle (biggest first)."""
    remote = Remote(url)
    outer = zipfile.ZipFile(remote)
    if not url.lower().endswith("bundle"):
        return [outer]
    inner = [i for i in outer.infolist()
             if PACKAGE.search(i.filename) and i.compress_type == zipfile.ZIP_STORED]
    result = []
    for info in sorted(inner, key=lambda i: -i.file_size)[:6]:
        remote.seek(info.header_offset + 26)
        lengths = remote.read(4)
        start = info.header_offset + 30 + int.from_bytes(lengths[:2], "little") \
            + int.from_bytes(lengths[2:], "little")
        result.append(zipfile.ZipFile(Slice(remote, start, info.file_size)))
    return result

def find_logo(zips, path):
    """Finds Logo.png even when it is stored as Logo.scale-100.png."""
    stem, ext = os.path.splitext(path.replace("\\", "/").lower())
    wanted = re.compile(re.escape(stem) + r"(\.[^/]*)?" + re.escape(ext) + "$")
    for z in zips:
        names = [n for n in z.namelist() if wanted.match(unquote(n).lower())]
        if names:
            names.sort(key=lambda n: ("contrast" in n.lower(), "scale-100" not in n.lower(), len(n)))
            return z.read(names[0])

def read_package(url):
    zips = packages(url)
    for z in zips:
        if "AppxManifest.xml" not in z.namelist():
            continue
        entry, logo, wide = {"x": 3}, None, None  # x: which details were collected
        for node in ET.fromstring(z.read("AppxManifest.xml")).iter():
            tag = node.tag.split("}")[-1]
            text = (node.text or "").strip()
            if text and not text.startswith("ms-resource:"):
                if tag == "PublisherDisplayName":
                    entry["p"] = text
                if tag == "Description":
                    entry["d"] = text
            if tag == "DefaultTile":
                wide = wide or node.get("Wide310x150Logo") or node.get("WideLogo")
            if tag == "SplashScreen" and node.get("Image"):
                wide = node.get("Image")  # the largest artwork a package normally has
                entry["sc"] = node.get("BackgroundColor", "")
            if tag == "Identity":
                entry["v"] = node.get("Version", "")
                entry["a"] = node.get("ProcessorArchitecture", "neutral")
            if tag in ("Capability", "DeviceCapability"):
                entry.setdefault("perms", []).append(node.get("Name", ""))
            about = node.get("Description", "")
            if tag == "VisualElements" and about and not about.startswith("ms-resource:"):
                entry["d"] = about
            if tag == "DisplayName" and node.text and not node.text.startswith("ms-resource:"):
                entry["n"] = node.text
            if tag == "VisualElements" and logo is None:
                entry["c"] = node.get("BackgroundColor", "")
                name = node.get("DisplayName", "")
                if name and not name.startswith("ms-resource:"):
                    entry["n"] = name
                logo = node.get("Square150x150Logo") or node.get("Logo")
        if logo is None:
            continue  # resource or framework package
        data = find_logo(zips, logo)
        if data:
            entry["i"] = "icons/" + hashlib.md5(url.encode()).hexdigest() + ".png"
            with open(os.path.join(APP, entry["i"]), "wb") as f:
                f.write(data)
        art = find_logo(zips, wide) if wide else None
        if art:
            entry["s"] = "icons/" + hashlib.md5(url.encode()).hexdigest() + "_wide.png"
            with open(os.path.join(APP, entry["s"]), "wb") as f:
                f.write(art)
        return entry
    return {"x": 3}

def crawl(limit=None, done=()):
    queue, seen, found = [HOME], {HOME}, []
    while queue and not (limit and len([u for u in found if unquote(u) not in done]) >= limit):
        folder = queue.pop(0)
        print("  reading %s (%d found)" % (unquote(folder[len(HOME):]) or "/", len(found)), flush=True)
        try:
            page = get(folder)[0].decode("utf-8", "replace")
        except OSError as error:
            print("  skipped that folder (%s)" % error)
            continue
        for row in re.findall(r"(?is)<tr[\s>].*?</tr>", page):
            link = re.search(r"""(?is)<a\s[^>]*?href\s*=\s*(["'])(.*?)\1""", row)
            if not link:
                continue
            href = html.unescape(link.group(2))
            if href.startswith(("..", "?")):
                continue
            url = urljoin(folder, href.replace(" ", "%20"))
            if url.endswith("/"):
                if url.startswith(HOME) and url not in seen:
                    seen.add(url)
                    queue.append(url)
            elif PACKAGE.search(url):
                found.append(url)
    return found

def saved_list():
    """The package list the app saved on this PC after its first search."""
    pattern = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages",
                           "AppxBoxStore_*", "LocalState", "apps.json")
    for path in glob.glob(pattern):
        try:
            with open(path, encoding="utf-8-sig") as f:
                return [quote(x["item"]["url"], safe=":/%?=&()[]~!$'*+,;@#") for x in json.load(f)]
        except (OSError, ValueError, KeyError):
            pass
    return []

def main():
    os.makedirs(os.path.join(APP, "icons"), exist_ok=True)
    catalog = {}
    if os.path.exists(CATALOG):
        with open(CATALOG, encoding="utf-8") as f:
            catalog = json.loads(f.read().split("=", 1)[1].strip().rstrip(";"))
    print("Finding packages...")
    limit = int(sys.argv[1].rstrip(".")) if len(sys.argv) > 1 else None
    found = saved_list()
    if found:
        print("Using the app's saved list of %d packages." % len(found))
    else:
        listing = os.path.join(os.path.dirname(APP), "found_packages.json")
        if os.path.exists(listing):
            with open(listing, encoding="utf-8") as f:
                found = json.load(f)
            print("Using the folder search saved last time (%d packages)." % len(found))
        else:
            found = crawl(limit, catalog)
            if not limit:
                with open(listing, "w", encoding="utf-8") as f:
                    json.dump(found, f)
    todo = [u for u in found if unquote(u) not in catalog][:limit]
    for number, url in enumerate(todo, 1):
        name = unquote(url.split("/")[-1])
        try:
            catalog[unquote(url)] = read_package(url)
            result = "ok"
        except NoRanges:
            sys.exit("Stopped: the server doesn't allow partial downloads.")
        except Exception as error:
            result = "skipped (%s)" % error
        print("%d/%d %s: %s  [%.1f MB used]" % (number, len(todo), name, result, used / 1e6))
        with open(CATALOG, "w", encoding="utf-8") as f:
            f.write("window.CATALOG = " + json.dumps(catalog) + ";\n")
    print("Finished. Register or package AppxBoxStore again to see the logos.")

if __name__ == "__main__":
    main()
