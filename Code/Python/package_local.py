from pathlib import Path
import re
import sys


def package(site: Path, destination: Path) -> None:
    html = (site / "index.html").read_text(encoding="utf-8")
    css = (site / "styles.css").read_text(encoding="utf-8")
    scripts = []
    local_scripts = re.compile(r'<script defer src="([a-zA-Z0-9_-]+\.js)"></script>')
    for name in local_scripts.findall(html):
        source = (site / name).read_text(encoding="utf-8")
        if "</script" in source.lower():
            raise ValueError(f"Inline script contains a closing tag in {name}")
        html = html.replace(f'  <script defer src="{name}"></script>\n', "", 1)
        scripts.append(f"<script>\n{source}\n</script>")
    html = html.replace('<link rel="stylesheet" href="styles.css">', f"<style>\n{css}\n</style>", 1)
    html = html.replace("</body>", "\n".join(scripts) + "\n</body>", 1)
    if local_scripts.search(html) or 'href="styles.css"' in html:
        raise ValueError("A required local asset was not packaged")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html, encoding="utf-8")
    print(f"Embedded the map data, stylesheet, and interaction code in {destination.name}")


if __name__ == "__main__":
    package(Path(sys.argv[1]), Path(sys.argv[2]))
