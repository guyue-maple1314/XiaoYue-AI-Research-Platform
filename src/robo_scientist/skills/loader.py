"""科研技能库加载器（T12）：解析 skills/ 下 SKILL.md，按任务描述自动检索并注入。

SKILL.md 约定（YAML frontmatter + Markdown 正文）：
    ---
    name: <技能名>
    description: <一句话说明 + 何时触发>
    triggers: [中文触发关键词, ...]
    ---
    正文：何时使用 / 步骤 / 资源 / 质量检查
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    triggers: tuple[str, ...]
    body: str
    path: str

    def render(self) -> str:
        return f"### 技能：{self.name}\n{self.description}\n\n{self.body.strip()}"


class SkillFormatError(ValueError):
    pass


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        raise SkillFormatError("缺少 YAML frontmatter（应以 --- 开始）")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise SkillFormatError("frontmatter 未闭合")
    import yaml

    meta = yaml.safe_load(parts[1]) or {}
    return meta, parts[2].strip()


def load_skill(path: str | Path) -> Skill:
    p = Path(path)
    meta, body = _parse_frontmatter(p.read_text(encoding="utf-8"))
    name = str(meta.get("name", "")).strip()
    description = str(meta.get("description", "")).strip()
    triggers = tuple(str(t).strip() for t in (meta.get("triggers") or []) if str(t).strip())
    if not name or not description or not triggers or not body:
        raise SkillFormatError(
            f"{p}：name/description/triggers/正文 均为必填（name={name!r} triggers={triggers}）"
        )
    return Skill(name=name, description=description, triggers=triggers, body=body, path=str(p))


def load_skills(root: str | Path) -> dict[str, Skill]:
    """加载目录下全部 <name>/SKILL.md；返回 name → Skill。"""
    skills: dict[str, Skill] = {}
    base = Path(root)
    if not base.exists():
        return skills
    for skill_md in sorted(base.glob("*/SKILL.md")):
        skill = load_skill(skill_md)
        skills[skill.name] = skill
    return skills


def score_skill(skill: Skill, query: str) -> float:
    """触发词命中打分（长触发词加权）；命中数/触发词数归一。"""
    q = query.lower()
    hits = sum(1.0 + 0.01 * len(t) for t in skill.triggers if t.lower() in q)
    return hits / max(1.0, len(skill.triggers)) if hits else 0.0


def search_skills(
    skills: dict[str, Skill], query: str, *, top_k: int = 2, min_score: float = 0.15
) -> list[Skill]:
    scored = [(score_skill(s, query), s) for s in skills.values()]
    scored = [(sc, s) for sc, s in scored if sc >= min_score]
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    return [s for _, s in scored[:top_k]]


def render_skills_prompt(hits: list[Skill]) -> str:
    if not hits:
        return ""
    blocks = "\n\n".join(s.render() for s in hits)
    return (
        "## 相关科研技能（请严格按步骤执行，并在输出中体现）\n\n"
        f"{blocks}\n\n（以上技能来自项目技能库，可引用其步骤编号。）"
    )


class SkillLibrary:
    """技能库门面：加载 + 检索 + 渲染，供 AgentRuntime 注入。"""

    def __init__(self, root: str | Path = "skills") -> None:
        self.root = Path(root)
        try:
            self.skills = load_skills(self.root)
        except SkillFormatError:
            self.skills = {}

    def search(self, query: str, *, top_k: int = 2) -> list[Skill]:
        return search_skills(self.skills, query, top_k=top_k)

    def names(self) -> list[str]:
        return sorted(self.skills)