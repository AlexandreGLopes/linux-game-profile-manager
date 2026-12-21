"""Gera a string de launch options a partir do registro + valores. Sem Gtk."""
import shlex
from dataclasses import dataclass, field

from ..hardware import VENDOR_SHORT, active_vendors
from .registry import AGGREGATES, AGGREGATES_QUOTED, OPTIONS, WRAPPER_ARGS_END, Option


def get_value(opt: Option, data: dict):
    """Valor do perfil para a opção (usa `absent` se a chave faltar)."""
    if opt.kind == "flag_text":
        return (
            bool(data.get(opt.key, opt.absent[0])),
            data.get(opt.value_key, opt.absent[1]),
        )
    return data.get(opt.key, opt.absent)


def is_active(opt: Option, value) -> bool:
    """Conta como 'ativa' na UI (contador das seções)."""
    if opt.kind == "flag":
        return bool(value)
    if opt.kind == "flag_text":
        return bool(value[0])
    value = (value or "").strip() if isinstance(value, str) else value
    return bool(value) and value != opt.absent


def vendor_relevant(opt: Option, vendor: str) -> bool:
    return "any" in opt.vendors or bool(opt.vendors & active_vendors(vendor))


def new_profile_defaults(vendor: str) -> dict:
    """Dict (formato do JSON de perfil) com os defaults de um perfil novo para o fabricante."""
    data = {}
    for opt in OPTIONS:
        if vendor in opt.defaults_by_vendor:
            value = opt.default_for(vendor)
        elif not vendor_relevant(opt, vendor):
            # opção de outro fabricante: não vem ligada num perfil novo
            value = {"flag": False, "flag_text": (False, opt.default[1] if opt.kind == "flag_text" else "")}.get(
                opt.kind, opt.default
            )
        else:
            value = opt.default
        if opt.kind == "flag_text":
            data[opt.key], data[opt.value_key] = value
        else:
            data[opt.key] = value
    return data


@dataclass
class CommandResult:
    command: str
    ignored: list = field(default_factory=list)  # opções ativas mas de outro fabricante

    def ignored_message(self, vendor: str):
        if not self.ignored:
            return ""
        by_vendor = {}
        for opt in self.ignored:
            for v in sorted(opt.vendors):
                by_vendor.setdefault(v, []).append(opt)
        label = " / ".join(VENDOR_SHORT.get(v, v) for v in sorted(by_vendor))
        return (
            f"Perfil tem {len(self.ignored)} opções {label} ignoradas "
            f"(GPU ativa: {VENDOR_SHORT.get(vendor, vendor)})"
        )


def build_command(data: dict, vendor: str) -> CommandResult:
    """Monta `ENV... wrappers... %command%` para o fabricante ativo."""
    items = []          # ("env", token) | ("agg", nome)
    wrappers = []       # (chave do wrapper, tokens)
    wrapper_args = {}   # chave do wrapper -> tokens de argumento
    aggs = {}           # nome -> lista de tokens | (sub, [tokens])
    placed = set()
    emitted_groups = set()
    ignored = []

    for opt in OPTIONS:
        value = get_value(opt, data)

        if opt.parent and not get_value(next(o for o in OPTIONS if o.key == opt.parent), data):
            continue

        tokens = opt.emit(value)
        if not tokens:
            continue

        if not vendor_relevant(opt, vendor):
            ignored.append(opt)
            continue

        if opt.group:
            if opt.group in emitted_groups:
                continue
            emitted_groups.add(opt.group)

        if opt.emit_to == "env":
            items.append(("env", tokens))
        elif opt.emit_to == "wrapper":
            wrappers.append((opt.key, tokens))
        elif opt.emit_to.startswith("args:"):
            wrapper_args.setdefault(opt.emit_to[5:], []).extend(tokens)
        else:
            agg, _, sub = opt.emit_to.partition("/")
            bucket = aggs.setdefault(agg, [])
            if sub:
                # sub-agregado: fps_metrics=avg+0.01+0.001, posicionado no 1º membro
                existing = next((b for b in bucket if isinstance(b, tuple) and b[0] == sub), None)
                if existing is None:
                    existing = (sub, [])
                    bucket.append(existing)
                existing[1].extend(tokens)
            else:
                bucket.extend(tokens)
            if agg not in placed:
                placed.add(agg)
                items.append(("agg", agg))

    parts = []
    for kind, payload in items:
        if kind == "env":
            parts.extend(payload)
            continue
        rendered = []
        for b in aggs[payload]:
            rendered.append(f"{b[0]}={'+'.join(b[1])}" if isinstance(b, tuple) else b)
        joined = AGGREGATES[payload].join(rendered)
        if payload in AGGREGATES_QUOTED:
            joined = shlex.quote(joined)
        parts.append(f"{payload}={joined}")

    for key, tokens in wrappers:
        parts.extend(tokens)
        parts.extend(wrapper_args.get(key, []))
        if key in WRAPPER_ARGS_END:
            parts.append(WRAPPER_ARGS_END[key])
    parts.append("%command%")
    return CommandResult(" ".join(parts), ignored)
