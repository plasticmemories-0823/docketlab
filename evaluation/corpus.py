"""A deterministic shipping desk fixture. No imports from the retrieval module."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from random import Random

from bridge.contract import History, Turn

SEED = 712023
FAMILIES = (
    "receipt",
    "revision",
    "cutoff",
    "join",
    "copies",
    "ledger",
    "followup",
    "preference",
    "handoff",
    "bilingual",
)
REPEATS = 12
BUDGETS = (8192, 42300)


@dataclass(frozen=True)
class Case:
    name: str
    message: str
    docs: dict[str, str]
    history: tuple[History, ...]
    conversation: tuple[Turn, ...]
    required: dict[str, str]


def build(family: str, lang: str, repeat: int) -> Case:
    """Paired translations share IDs, quantities, document slots and positions."""
    if lang not in ("en", "zh") or not 0 <= repeat < REPEATS:
        raise ValueError("Unknown translation or layout")
    rng = Random(SEED + 100 * FAMILIES.index(family) + repeat)
    refs = [f"PK-{x}" for x in rng.sample(range(10000, 90000), 1000)]
    ref = refs[0]
    bay = f"B{rng.randint(1, 15):02}"
    count = rng.randint(15, 80)
    new = count - rng.randint(2, 10)
    seal = f"RX-{rng.randint(10000, 59999)}"

    def t(english, chinese, *, reverse=False):
        return chinese if (lang == "zh") != reverse else english

    def entry(key, *, reverse=False):
        gate = f"B{rng.randint(1, 15):02}"
        boxes = rng.randint(15, 80)
        trays = rng.randint(1, 6)
        hour = f"{rng.randint(7, 22):02}:{rng.randint(0, 59):02}"
        scan = f"RX-{rng.randint(60000, 99999)}"
        clerk = f"C{rng.randint(10, 99)}"
        en, zh = rng.choice(
            (
                (
                    f"{key} | {hour} | Receiving clerk {clerk} counted {boxes} cartons and {trays} reusable trays at bay {gate}.",
                    f"{key} | {hour} | 收货员 {clerk} 在 {gate} 月台清点了 {boxes} 箱货物和 {trays} 个周转托盘。",
                ),
                (
                    f"{key} | {hour} | Dispatch desk approved the revised request for {boxes} cartons. Seal {scan} issued.",
                    f"{key} | {hour} | 发运台批准了修订后的申请，共 {boxes} 箱。已签发封签 {scan}。",
                ),
                (
                    f"{key} | {hour} | Scanner {clerk} recorded a transfer to bay {gate}. Driver receipt pending.",
                    f"{key} | {hour} | 扫描员 {clerk} 记录了转运至 {gate} 月台的操作，正在等司机回执。",
                ),
                (
                    f"{key} | {hour} | Inspection room {gate} logged seal {scan}. Record {boxes} cartons on the shift report.",
                    f"{key} | {hour} | 验货室 {gate} 已登记封签 {scan}。请在交班报告中填写 {boxes} 箱。",
                ),
                (
                    f"{key} | {hour} | Customer requested unloading at bay {gate}. Clerk {clerk} confirmed by mail.",
                    f"{key} | {hour} | 客户要求在 {gate} 月台卸货。工作人员 {clerk} 已通过邮件确认。",
                ),
                (
                    f"{key} | {hour} | Desk {clerk} asked for a dry run with {boxes} cartons. No sign-off yet.",
                    f"{key} | {hour} | 值班员 {clerk} 申请使用 {boxes} 箱货物演练。尚未签字。",
                ),
            )
        )
        return t(en, zh, reverse=reverse)

    # One background row per unrelated shipment. Four more logs arrive by mail or chat.
    files = [f"shift-{n:02}.md" for n in range(1, 10)]
    sessions = ["mail-1", "mail-2", "chat-1", "chat-2"]
    stream = iter(refs[20:])
    bins = {}
    for name in files + sessions:
        n = rng.randint(55, 68) if name in files else rng.randint(34, 45)
        bins[name] = [
            entry(next(stream), reverse=family == "bilingual" and rng.random() < 0.4)
            for _ in range(n)
        ]
    a, b = rng.sample(files, 2)
    mail, chat = rng.choice(sessions[:2]), rng.choice(sessions[2:])
    required = {}
    turns = []
    for key in refs[8:15]:
        turns.extend(
            [
                Turn(
                    "user",
                    t(f"Is the log for {key} ready?", f"{key} 的日志准备好了吗？"),
                ),
                Turn("assistant", t("I will check.", "我去核对一下。")),
            ]
        )

    def add(label, dest, text):
        required[label] = text
        bins[dest].append(text)

    receipt = t(
        f"{ref} | 11:45 | Receiving clerk C48 counted {count} cartons and 3 reusable trays at bay {bay}.",
        f"{ref} | 11:45 | 收货员 C48 在 {bay} 月台清点了 {count} 箱货物和 3 个周转托盘。",
        reverse=family == "bilingual",
    )
    if family in ("receipt", "bilingual"):
        query = t(
            f"Which bay and carton count did the receiving clerk record for {ref}?",
            f"收货员给 {ref} 记录了哪个月台和多少箱货物？",
        )
        add("receipt", a, receipt)
    elif family == "revision":
        query = t(
            f"For {ref}, compare the original signed quantity with the replacement approved by both desks.",
            f"请对比 {ref} 的原签字数量和双方批准的替代数量。",
        )
        add(
            "signed",
            a,
            t(
                f"{ref} | 08:05 | Original request signed for {count} cartons.",
                f"{ref} | 08:05 | 原申请已签字，数量为 {count} 箱。",
            ),
        )
        bins[b].append(
            t(
                f"{ref} | 09:00 | A replacement of {count + 4} cartons was proposed but never approved.",
                f"{ref} | 09:00 | 有人提议替换为 {count + 4} 箱，但未获批准。",
            )
        )
        add(
            "amendment",
            mail,
            t(
                f"{ref} | 10:40 | Both desks approved {new} cartons. This supersedes the morning request.",
                f"{ref} | 10:40 | 双方批准改为 {new} 箱，取代上午的申请。",
            ),
        )
    elif family == "cutoff":
        end = rng.randint(5, 14)
        cutoff = f"10:{3 * end + 1:02}"
        query = t(
            f"Which two bays did {ref} visit last by {cutoff}? Use scan times even for delayed entries.",
            f"截至 {cutoff}，{ref} 最后经过哪两个月台？按扫描时间判断，包括延迟登记的记录。",
        )
        # Times refer to a single day. Visit order and log order can differ.
        for i in range(20):
            gate = f"B{(i + count) % 15 + 1:02}"
            when = f"10:{3 * i:02}"
            logged = f"11:{rng.randint(0, 59):02}"
            line = t(
                f"{ref} | Scan {when} at bay {gate}. Logged at {logged}.",
                f"{ref} | {when} 在 {gate} 月台扫描。{logged} 登记。",
            )
            file = rng.choice((a, b, mail))
            if i in (end - 1, end):
                add("last" if i == end else "previous", file, line)
            else:
                bins[file].append(line)
    elif family == "join":
        query = t(
            f"Which seal was assigned to {ref}, and which inspection room accepted that seal?",
            f"{ref} 分配到哪个封签？哪个验货室收下了此封签？",
        )
        add(
            "assignment",
            a,
            t(
                f"{ref} | The dispatch desk assigned seal {seal} at 08:00.",
                f"{ref} | 发运台于 08:00 分配封签 {seal}。",
            ),
        )
        add(
            "acceptance",
            b,
            t(
                f"Inspection room {bay} accepted seal {seal} at 10:15.",
                f"验货室 {bay} 于 10:15 收下封签 {seal}。",
            ),
        )
    elif family == "copies":
        query = t(
            f"For {ref}, identify the clerks who signed off the dry run and the live unload.",
            f"{ref} 的演练和正式卸货分别由哪位工作人员签字？",
        )
        signed = rng.sample(range(25), 2)
        for i in range(25):
            clerk = f"C{20 + i}"
            if i in signed:
                dry = i == signed[0]
                phase = t("dry run", "演练") if dry else t("live unload", "正式卸货")
                add(
                    "dry" if dry else "live",
                    a,
                    t(
                        f"{ref} | Clerk {clerk} signed off the {phase} with {count} cartons.",
                        f"{ref} | 工作人员 {clerk} 已为 {count} 箱货物的{phase}签字。",
                    ),
                )
            else:
                bins[a].append(
                    t(
                        f"{ref} | Clerk {clerk} requested a dry run before live unload with {count} cartons. Unsigned.",
                        f"{ref} | 工作人员 {clerk} 申请在正式卸货之前用 {count} 箱货物演练。尚未签字。",
                    )
                )
    elif family == "ledger":
        keys = ", ".join(refs[:4])
        query = t(
            f"Which receiving bay appears on each receipt for {keys}?",
            f"请逐一列出这四份回执的收货月台，运单号为 {keys}。",
        )
        for i, key in enumerate(refs[:4], 1):
            gate = f"B{rng.randint(1, 15):02}"
            add(
                f"receipt_{i}",
                a,
                t(
                    f"{key} | Receipt acknowledged at receiving bay {gate}.",
                    f"{key} | 已在收货月台 {gate} 签收回执。",
                ),
            )
    elif family == "followup":
        query = t(
            "Which bay and how many cartons were on that receipt?",
            "那张回执写了哪个月台和多少箱？",
        )
        focus = t(f"Let's review shipment {ref}.", f"我们来看看运单 {ref}。")
        turns[-2] = Turn("user", focus)
        required["referent"] = focus
        add("receipt", a, receipt)
    elif family == "preference":
        query = t(
            f"Report the count for {ref} according to my usual convention.",
            f"请按我的惯例汇报 {ref} 的数量。",
        )
        policy = rng.choice(
            (
                t(
                    "Always count cartons separately from trays in my reports.",
                    "我的报告必须分别统计货箱和托盘。",
                ),
                t(
                    "For future reports include the trays in the count of handling units.",
                    "今后的报告请将托盘计入装卸单元总数。",
                ),
                t(
                    "My reporting convention counts cartons alone.",
                    "我的汇报惯例是只统计货箱。",
                ),
            )
        )
        required["convention"] = policy
        turns[0] = Turn("user", policy)
        add("receipt", a, receipt)
    elif family == "handoff":
        query = t(
            f"Compare the customer's original unloading bay for {ref} with the bay the driver used.",
            f"对比 {ref} 客户最初指定的卸货月台与司机实际使用的月台。",
        )
        dest = f"B{int(bay[1:]) % 15 + 1:02}"
        add(
            "requested",
            mail,
            t(
                f"{ref} | 07:45 | Customer requested unloading at bay {bay}.",
                f"{ref} | 07:45 | 客户要求在 {bay} 月台卸货。",
            ),
        )
        add(
            "actual",
            chat,
            t(
                f"{ref} | 12:30 | Driver confirmed unloading at bay {dest} due to a queue.",
                f"{ref} | 12:30 | 司机确认因排队改在 {dest} 月台卸货。",
            ),
        )
    else:
        raise ValueError(family)

    for rows in bins.values():
        rng.shuffle(rows)
    return Case(
        f"{family}-{lang}-{repeat:02}",
        query,
        {name: "\n".join(bins[name]) for name in files},
        tuple(
            History(name, name.split("-")[0], 1900000000 + i, "\n".join(bins[name]))
            for i, name in enumerate(sessions)
        ),
        tuple(turns),
        required,
    )


def cases():
    for family in FAMILIES:
        for lang in ("en", "zh"):
            for index in range(REPEATS):
                yield build(family, lang, index)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def manifest():
    corpus = hashlib.sha256()
    labels = hashlib.sha256()
    n = facts = 0
    for item in cases():
        n += 1
        facts += len(item.required)
        corpus.update((canonical(asdict(item)) + "\n").encode("utf8"))
        labels.update((canonical([item.name, item.required]) + "\n").encode("utf8"))
    return {
        "seed": SEED,
        "cases": n,
        "required_sentences": facts,
        "budgets": list(BUDGETS),
        "corpus_sha256": corpus.hexdigest(),
        "required_sha256": labels.hexdigest(),
    }


if __name__ == "__main__":
    print(json.dumps(manifest(), indent=2))
