"""Group feed items into stories. Does not delete publications."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.clustering.similarity import BLOCK_TOKEN_MAX_DOCS, token_set_from_clean, tokens_match
from app.processing.normalize import content_hash
from app.processing.text import clean_oneline, clean_text

MAX_LEXICAL_GAP = timedelta(days=7)


@dataclass(frozen=True)
class StoryItem:
    id: int
    title: str | None
    body_text: str
    content_hash: str | None
    published_at: datetime | None


@dataclass(frozen=True)
class ClusterPlan:
    """One story of at least two publications."""

    member_ids: tuple[int, ...]
    primary_id: int
    exact_ids: frozenset[int]
    title: str | None


@dataclass(frozen=True)
class StoredCluster:
    """Cluster row already in the database, members as (feed_item_id, is_primary)."""

    id: int
    title: str | None
    summary: str | None
    members: tuple[tuple[int, bool], ...]


@dataclass(frozen=True)
class AssignedCluster:
    """Plan matched to an existing cluster id, or None when a new row is needed."""

    cluster_id: int | None
    summary: str | None
    plan: ClusterPlan


@dataclass(frozen=True)
class MemberView:
    feed_item_id: int
    role: str
    kind: str
    title: str | None


@dataclass(frozen=True)
class ClusterView:
    cluster_id: int | None
    title: str | None
    primary_id: int
    members: tuple[MemberView, ...]


@dataclass(frozen=True)
class _PreparedItem:
    """Предвычисленные очищенные тексты и токены элемента для кластеризации."""

    item: StoryItem
    clean_title: str | None
    clean_body_len: int
    has_content: bool
    text_digest: str
    title_tokens: frozenset[str]
    body_tokens: frozenset[str]
    naive_published_at: datetime | None


def _prepare_item(item: StoryItem) -> _PreparedItem:
    cleaned_title = clean_oneline(item.title)
    cleaned_body = clean_text(item.body_text)
    has_content = bool(cleaned_title or cleaned_body)
    digest = content_hash(cleaned_title, cleaned_body) if has_content else ""
    return _PreparedItem(
        item=item,
        clean_title=cleaned_title,
        clean_body_len=len(cleaned_body),
        has_content=has_content,
        text_digest=digest,
        title_tokens=frozenset(token_set_from_clean(cleaned_title or "")),
        body_tokens=frozenset(token_set_from_clean(cleaned_body)),
        naive_published_at=_naive_utc(item.published_at) if item.published_at is not None else None,
    )


def build_plans(items: list[StoryItem]) -> list[ClusterPlan]:
    """Cluster exact hashes and similar title/body pairs.

    A single publication is not a cluster. Summary and importance are not read.
    """
    if len({item.id for item in items}) != len(items):
        raise ValueError("duplicate feed item id")
    if len(items) < 2:
        return []

    parent = {item.id: item.id for item in items}
    members = {item.id: {item.id} for item in items}

    def find(item_id: int) -> int:
        while parent[item_id] != item_id:
            parent[item_id] = parent[parent[item_id]]
            item_id = parent[item_id]
        return item_id

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root == right_root:
            return
        if left_root < right_root:
            parent[right_root] = left_root
            members[left_root].update(members.pop(right_root))
        else:
            parent[left_root] = right_root
            members[right_root].update(members.pop(left_root))

    prepared = {item.id: _prepare_item(item) for item in items}
    stored_buckets: dict[str, list[int]] = defaultdict(list)
    text_buckets: dict[str, list[int]] = defaultdict(list)
    for item in items:
        prep = prepared[item.id]
        if not prep.has_content:
            continue
        stored = (item.content_hash or "").strip()
        if stored:
            stored_buckets[stored].append(item.id)
        text_buckets[prep.text_digest].append(item.id)
    for bucket in list(stored_buckets.values()) + list(text_buckets.values()):
        if len(bucket) < 2:
            continue
        head = bucket[0]
        for other in bucket[1:]:
            union(head, other)

    for left_id, right_id in sorted(_candidate_pairs(prepared)):
        if find(left_id) == find(right_id):
            continue
        left = prepared[left_id]
        right = prepared[right_id]
        if _lexically_compatible(left, right) and _groups_compatible(
            left_id, right_id, find, members, prepared
        ):
            union(left_id, right_id)

    grouped: dict[int, list[_PreparedItem]] = defaultdict(list)
    for item in items:
        grouped[find(item.id)].append(prepared[item.id])

    plans: list[ClusterPlan] = []
    for group in grouped.values():
        if len(group) < 2:
            continue
        primary = _choose_primary(group)
        plans.append(
            ClusterPlan(
                member_ids=tuple(sorted(entry.item.id for entry in group)),
                primary_id=primary.item.id,
                exact_ids=_exact_ids(group),
                title=primary.clean_title,
            )
        )
    plans.sort(key=lambda plan: plan.member_ids)
    return plans


def assign_clusters(
    existing: list[StoredCluster], plans: list[ClusterPlan]
) -> list[AssignedCluster]:
    """Reuse the cluster that already holds the most members of each plan.

    Each existing id is used at most once. Unmatched plans need a new row.
    Existing summaries are returned unchanged so a re-run does not wipe them.
    """
    pairs: list[tuple[int, int, int, int, int]] = []
    for index, plan in enumerate(plans):
        wanted = set(plan.member_ids)
        for cluster in existing:
            have = {feed_item_id for feed_item_id, _primary in cluster.members}
            overlap = len(wanted & have)
            if overlap:
                pairs.append((overlap, -cluster.id, -index, cluster.id, index))
    pairs.sort(reverse=True)

    used_plans: set[int] = set()
    used_clusters: set[int] = set()
    chosen: dict[int, int] = {}
    for _overlap, _neg_id, _neg_index, cluster_id, index in pairs:
        if index in used_plans or cluster_id in used_clusters:
            continue
        used_plans.add(index)
        used_clusters.add(cluster_id)
        chosen[index] = cluster_id

    by_id = {cluster.id: cluster for cluster in existing}
    assigned: list[AssignedCluster] = []
    for index, plan in enumerate(plans):
        cluster_id = chosen.get(index)
        summary = by_id[cluster_id].summary if cluster_id is not None else None
        assigned.append(AssignedCluster(cluster_id=cluster_id, summary=summary, plan=plan))
    return assigned


def stale_cluster_ids(existing: list[StoredCluster], assigned: list[AssignedCluster]) -> list[int]:
    """Cluster ids that this run no longer uses. Publications are not included."""
    keep = {slot.cluster_id for slot in assigned if slot.cluster_id is not None}
    return sorted(cluster.id for cluster in existing if cluster.id not in keep)


def cluster_views(
    plans: list[ClusterPlan],
    items: list[StoryItem],
    cluster_ids: list[int | None] | None = None,
) -> list[ClusterView]:
    by_id = {item.id: item for item in items}
    views: list[ClusterView] = []
    for index, plan in enumerate(plans):
        cluster_id = None if cluster_ids is None else cluster_ids[index]
        ordered = (
            plan.primary_id,
            *[item_id for item_id in plan.member_ids if item_id != plan.primary_id],
        )
        members: list[MemberView] = []
        for feed_item_id in ordered:
            item = by_id[feed_item_id]
            members.append(
                MemberView(
                    feed_item_id=feed_item_id,
                    role="primary" if feed_item_id == plan.primary_id else "member",
                    kind="exact" if feed_item_id in plan.exact_ids else "similar",
                    title=clean_oneline(item.title),
                )
            )
        views.append(
            ClusterView(
                cluster_id=cluster_id,
                title=plan.title,
                primary_id=plan.primary_id,
                members=tuple(members),
            )
        )
    return views


def unclustered_count(plans: list[ClusterPlan], items: list[StoryItem]) -> int:
    covered = sum(len(plan.member_ids) for plan in plans)
    return len(items) - covered


def format_report(views: list[ClusterView], *, unclustered: int, dry_run: bool) -> str:
    lines: list[str] = []
    new_index = 0
    for view in views:
        if view.cluster_id is None:
            new_index += 1
            label = f"new-{new_index}"
        else:
            label = str(view.cluster_id)
        lines.append(f"cluster={label}\tprimary={view.primary_id}\ttitle={view.title or ''}")
        for member in view.members:
            lines.append(
                f"{member.feed_item_id}\t{member.role}\t{member.kind}\t{member.title or ''}"
            )
    suffix = " dry-run" if dry_run else ""
    lines.append(f"clusters={len(views)} unclustered={unclustered}{suffix}")
    return "\n".join(lines)


def _choose_primary(group: list[_PreparedItem]) -> _PreparedItem:
    """Longest cleaned body, then newest published_at, then smallest id."""

    def sort_key(entry: _PreparedItem) -> tuple[int, datetime, int]:
        published = entry.item.published_at or datetime.min
        if published.tzinfo is not None:
            published = published.replace(tzinfo=None)
        return (entry.clean_body_len, published, -entry.item.id)

    return max(group, key=sort_key)


def _exact_ids(group: list[_PreparedItem]) -> frozenset[int]:
    stored: dict[str, list[int]] = defaultdict(list)
    texts: dict[str, list[int]] = defaultdict(list)
    for entry in group:
        if not entry.has_content:
            continue
        key = (entry.item.content_hash or "").strip()
        if key:
            stored[key].append(entry.item.id)
        texts[entry.text_digest].append(entry.item.id)
    exact: list[int] = []
    for bucket in list(stored.values()) + list(texts.values()):
        if len(bucket) > 1:
            exact.extend(bucket)
    return frozenset(exact)


def _lexically_compatible(left: _PreparedItem, right: _PreparedItem) -> bool:
    if left.naive_published_at is not None and right.naive_published_at is not None:
        if abs(left.naive_published_at - right.naive_published_at) > MAX_LEXICAL_GAP:
            return False
    return tokens_match(
        left.title_tokens,
        left.body_tokens,
        right.title_tokens,
        right.body_tokens,
    )


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _groups_compatible(
    left_id: int,
    right_id: int,
    find,
    members: dict[int, set[int]],
    prepared: dict[int, _PreparedItem],
) -> bool:
    """Avoid a lexical bridge between two otherwise unrelated groups."""
    left_root, right_root = find(left_id), find(right_id)
    return all(
        _exact_match(prepared[left], prepared[right])
        or _lexically_compatible(prepared[left], prepared[right])
        for left in members[left_root]
        for right in members[right_root]
    )


def _exact_match(left: _PreparedItem, right: _PreparedItem) -> bool:
    return left.has_content and right.has_content and bool(
        (left.item.content_hash and left.item.content_hash == right.item.content_hash)
        or left.text_digest == right.text_digest
    )


def _candidate_pairs(prepared: dict[int, _PreparedItem]) -> set[tuple[int, int]]:
    postings: dict[str, list[int]] = defaultdict(list)
    for item_id, entry in prepared.items():
        for token in entry.title_tokens | entry.body_tokens:
            postings[token].append(item_id)
    pairs: set[tuple[int, int]] = set()
    for ids in postings.values():
        unique = sorted(set(ids))
        if len(unique) < 2 or len(unique) > BLOCK_TOKEN_MAX_DOCS:
            continue
        for index, left in enumerate(unique):
            for right in unique[index + 1 :]:
                pairs.add((left, right))
    return pairs
