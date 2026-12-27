/* Screen-space label layout, independent of the map provider. Coordinates are CSS pixels. */
/* Bubbles grow a little with the places inside them; styles.css matches these sizes (.cluster, .m, .l). */
function clusterSize(n) {
  return n >= 50 ? 38 : n >= 10 ? 34 : 30;
}
function clusterMapLabels(items, protectedId = null, gap = 8) {
  const groups = [];
  const overlaps = (a, b) =>
    Math.abs(a.x - b.x) < (a.width + b.width) / 2 + gap &&
    Math.abs(a.y - b.y) < (a.height + b.height) / 2 + gap;
  function make(members) {
    const n = members.length;
    return {
      members,
      x: members.reduce((s, p) => s + p.x, 0) / n,
      y: members.reduce((s, p) => s + p.y, 0) / n,
      width: n === 1 ? members[0].width : Math.max(clusterSize(n), String(n).length * 7 + 18),
      height: n === 1 ? members[0].height : clusterSize(n),
      protected: n === 1 && members[0].id === protectedId,
    };
  }
  const ordered = [...items].sort(
    (a, b) => a.x - b.x || a.y - b.y || String(a.id).localeCompare(String(b.id)),
  );
  for (const item of ordered) {
    const next = make([item]);
    const candidates = next.protected
      ? []
      : groups.filter((g) => !g.protected && overlaps(g, next));
    const nearest = candidates.sort(
      (a, b) => Math.hypot(a.x - next.x, a.y - next.y) - Math.hypot(b.x - next.x, b.y - next.y),
    )[0];
    if (nearest) groups[groups.indexOf(nearest)] = make([...nearest.members, item]);
    else groups.push(next);
  }
  // A changed cluster centre can touch another label. Settle those collisions too.
  let changed = true;
  while (changed) {
    changed = false;
    outer: for (let i = 0; i < groups.length; i++)
      for (let j = i + 1; j < groups.length; j++) {
        if (groups[i].protected || groups[j].protected || !overlaps(groups[i], groups[j])) continue;
        groups[i] = make([...groups[i].members, ...groups[j].members]);
        groups.splice(j, 1);
        changed = true;
        break outer;
      }
  }
  return groups;
}

export { clusterSize, clusterMapLabels };
