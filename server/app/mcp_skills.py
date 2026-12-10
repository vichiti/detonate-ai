"""Skills over MCP (extension io.modelcontextprotocol/skills): serve every folder in app/skills/.

Each folder with a SKILL.md is one skill. Its files are MCP resources at skill://<name>/<path>,
listed with their sha256 digest and size so a client can cache them and spot changes.
skills/list returns all skills, skills/get one. The SDK has the protocol pieces but doesn't read
folders, so this file does that part.
"""

import hashlib
from pathlib import Path

import mcp_types as types
import yaml
from mcp.server.mcpserver import Extension, MethodBinding, ResourceBinding
from mcp.server.mcpserver.resources import TextResource
from mcp.shared.exceptions import MCPError

SKILLS = "io.modelcontextprotocol/skills"
SKILLS_DIR = Path(__file__).resolve().parent / "skills"
MIME = {".md": "text/markdown", ".toml": "application/toml"}


def frontmatter(text):
    """The YAML block between the first two '---' lines of SKILL.md."""
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md must start with a --- frontmatter block")
    block = text[4:].split("\n---", 1)[0]
    data = yaml.safe_load(block) or {}
    if not data.get("name") or not data.get("description"):
        raise ValueError("SKILL.md frontmatter needs a name and a description")
    return data


def load_skill(folder):
    """(skill entry for skills/list, {uri: (text, mime)} for its files)."""
    files = {}
    resources = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        relative = path.relative_to(folder).as_posix()
        data = path.read_bytes()
        uri = f"skill://{folder.name}/{relative}"
        files[uri] = (data.decode("utf-8"), MIME.get(path.suffix, "text/plain"))
        resources.append({"uri": uri, "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "size": len(data)})
    meta = frontmatter(files[f"skill://{folder.name}/SKILL.md"][0])
    if meta["name"] != folder.name:
        raise ValueError(f"skill name {meta['name']!r} must match its folder {folder.name!r}")
    return {"uri": f"skill://{folder.name}/SKILL.md", "frontmatter": meta, "resources": resources}, files


def load_skills(root=SKILLS_DIR):
    skills, files = {}, {}
    for folder in sorted(p for p in root.iterdir() if (p / "SKILL.md").is_file()):
        skill, skill_files = load_skill(folder)
        skills[skill["uri"]] = skill
        files.update(skill_files)
    return skills, files


class SkillParams(types.RequestParams):
    uri: str


class SkillsOverMCP(Extension):
    identifier = SKILLS

    def __init__(self, root=SKILLS_DIR):
        self.skills, self.files = load_skills(root)

    def resources(self):
        return [ResourceBinding(TextResource(uri=uri, name=uri.removeprefix("skill://"), mime_type=mime, text=text))
                for uri, (text, mime) in self.files.items()]

    def methods(self):
        return [MethodBinding("skills/list", types.PaginatedRequestParams, self.list_skills),
                MethodBinding("skills/get", SkillParams, self.get_skill)]

    async def list_skills(self, ctx, params):
        return {"skills": list(self.skills.values())}

    async def get_skill(self, ctx, params: SkillParams):
        if params.uri not in self.skills:
            raise MCPError(types.INVALID_PARAMS, f"Unknown skill {params.uri!r}")
        return {"skill": self.skills[params.uri]}
