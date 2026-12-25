/* IvoTrace HTML report. Self-contained: no network access, no external library. */
(function () {
  "use strict";

  var payload = JSON.parse(document.getElementById("ivotrace-data").textContent);
  var graph = payload.graph;
  var summary = payload.summary;
  var SVG_NS = "http://www.w3.org/2000/svg";

  // ------------------------------------------------------------------ indexes
  var datasets = {};
  var columns = {};
  var transformations = {};
  var inEdges = {};
  var outEdges = {};
  var inDataset = {};
  var coverageByTx = {};

  graph.datasets.forEach(function (ds) {
    datasets[ds.id] = ds;
    ds.columns.forEach(function (col) {
      columns[col.id] = { col: col, ds: ds };
    });
  });
  graph.transformations.forEach(function (tx) { transformations[tx.id] = tx; });
  graph.edges.forEach(function (e) {
    (outEdges[e.source] = outEdges[e.source] || []).push(e);
    if (e.target_type === "dataset") {
      (inDataset[e.target] = inDataset[e.target] || []).push(e);
    } else {
      (inEdges[e.target] = inEdges[e.target] || []).push(e);
    }
  });
  graph.coverage.forEach(function (c) {
    if (c.transformation_id) {
      (coverageByTx[c.transformation_id] = coverageByTx[c.transformation_id] || []).push(c);
    }
  });

  function datasetOf(columnId) {
    var entry = columns[columnId];
    return entry ? entry.ds.id : columnId.slice(0, columnId.lastIndexOf("#"));
  }

  function el(tag, attrs, text) {
    var node = document.createElementNS(SVG_NS, tag);
    for (var key in attrs) { node.setAttribute(key, attrs[key]); }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }

  function h(tag, attrs, children) {
    var node = document.createElement(tag);
    attrs = attrs || {};
    for (var key in attrs) {
      if (key === "text") { node.textContent = attrs[key]; }
      else if (key === "onclick") { node.addEventListener("click", attrs[key]); }
      else { node.setAttribute(key, attrs[key]); }
    }
    (children || []).forEach(function (child) {
      if (child === null || child === undefined) { return; }
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function columnLabel(col) { return col.name === "*" ? "* unknown columns" : col.name; }
  function where(loc) { return loc ? loc.file + ":" + loc.start_line : ""; }

  // ------------------------------------------------------------------ layout
  var BOX_W = 250, HEAD_H = 40, ROW_H = 22, GAP_X = 130, GAP_Y = 30, PAD_BOTTOM = 8;

  var dsSucc = {}, dsPred = {};
  graph.datasets.forEach(function (ds) { dsSucc[ds.id] = {}; dsPred[ds.id] = {}; });
  graph.edges.forEach(function (e) {
    var s = datasetOf(e.source);
    var t = e.target_type === "dataset" ? e.target : datasetOf(e.target);
    if (s !== t && dsSucc[s] && dsPred[t]) { dsSucc[s][t] = true; dsPred[t][s] = true; }
  });

  // Longest-path layering; cycles are broken by bounding the number of passes.
  var layer = {};
  var ids = graph.datasets.map(function (d) { return d.id; });
  ids.forEach(function (id) { layer[id] = 0; });
  for (var pass = 0; pass < ids.length; pass++) {
    var changed = false;
    ids.forEach(function (id) {
      Object.keys(dsPred[id]).forEach(function (p) {
        if (layer[p] + 1 > layer[id] && layer[p] + 1 <= ids.length) { layer[id] = layer[p] + 1; changed = true; }
      });
    });
    if (!changed) { break; }
  }
  var layers = [];
  ids.forEach(function (id) { (layers[layer[id]] = layers[layer[id]] || []).push(id); });
  layers = layers.filter(Boolean);

  function boxHeight(ds) { return HEAD_H + ds.columns.length * ROW_H + PAD_BOTTOM; }
  var pos = {};
  function place() {
    layers.forEach(function (ids, li) {
      var y = 0;
      ids.forEach(function (id) {
        pos[id] = { x: li * (BOX_W + GAP_X), y: y };
        y += boxHeight(datasets[id]) + GAP_Y;
      });
    });
  }
  // Order each layer by the mean position of its predecessors (two sweeps).
  place();
  for (var sweep = 0; sweep < 2; sweep++) {
    layers.forEach(function (ids, li) {
      if (li === 0) { return; }
      var score = {};
      ids.forEach(function (id) {
        var preds = Object.keys(dsPred[id]);
        score[id] = preds.length
          ? preds.reduce(function (sum, p) { return sum + pos[p].y; }, 0) / preds.length
          : Infinity;
      });
      ids.sort(function (a, b) { return score[a] - score[b] || (a < b ? -1 : 1); });
      place();
    });
  }

  function columnY(columnId) {
    var entry = columns[columnId];
    if (!entry) { return null; }
    var index = entry.ds.columns.indexOf(entry.col);
    return pos[entry.ds.id].y + HEAD_H + index * ROW_H + ROW_H / 2;
  }

  // ------------------------------------------------------------------ drawing
  var svg = document.getElementById("graph");
  var viewport = document.getElementById("viewport");
  var edgeLayer = document.getElementById("edges");
  var nodeLayer = document.getElementById("nodes");
  var edgeNodes = [];
  var colNodes = {};
  var dsNodes = {};

  graph.datasets.forEach(function (ds) {
    var p = pos[ds.id];
    var g = el("g", { "class": "ds kind-" + ds.kind, transform: "translate(" + p.x + "," + p.y + ")" });
    g.appendChild(el("rect", { "class": "box", width: BOX_W, height: boxHeight(ds), rx: 6 }));
    var head = el("g", { "class": "head", tabindex: "0", role: "button", "aria-label": "Dataset " + ds.name });
    head.appendChild(el("rect", { "class": "headbg", width: BOX_W, height: HEAD_H - 4, rx: 6 }));
    var title = ds.name.length > 32 ? ds.name.slice(0, 31) + "\u2026" : ds.name;
    head.appendChild(el("text", { "class": "title", x: 12, y: 18 }, title));
    var kindText = ds.kind + (ds.origin === "defined" ? ", defined here" : ds.origin === "catalog" ? ", from catalog" : "");
    head.appendChild(el("text", { "class": "kind", x: 12, y: 32 }, kindText));
    head.appendChild(el("title", {}, ds.id));
    head.addEventListener("click", function (ev) { ev.stopPropagation(); selectDataset(ds.id); });
    head.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectDataset(ds.id); } });
    g.appendChild(head);
    ds.columns.forEach(function (col, i) {
      var row = el("g", {
        "class": "col" + (col.name === "*" ? " wild" : ""),
        transform: "translate(0," + (HEAD_H + i * ROW_H) + ")",
        tabindex: "0", role: "button", "aria-label": "Column " + ds.name + "." + col.name
      });
      row.appendChild(el("rect", { x: 4, width: BOX_W - 8, height: ROW_H, rx: 3 }));
      row.appendChild(el("text", { "class": "name", x: 12, y: 15 }, columnLabel(col)));
      if (col.data_type) {
        row.appendChild(el("text", { "class": "type", x: BOX_W - 12, y: 15, "text-anchor": "end" }, col.data_type.slice(0, 18)));
      }
      row.addEventListener("click", function (ev) { ev.stopPropagation(); selectColumn(col.id); });
      row.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectColumn(col.id); } });
      g.appendChild(row);
      colNodes[col.id] = row;
    });
    nodeLayer.appendChild(g);
    dsNodes[ds.id] = g;
  });

  graph.edges.forEach(function (e) {
    var sDs = datasetOf(e.source);
    var tDs = e.target_type === "dataset" ? e.target : datasetOf(e.target);
    if (!pos[sDs] || !pos[tDs]) { return; }
    var x1 = pos[sDs].x + BOX_W, y1 = columnY(e.source);
    var x2 = pos[tDs].x, y2 = e.target_type === "dataset" ? pos[tDs].y + 20 : columnY(e.target);
    if (y1 === null || y2 === null) { return; }
    var d;
    if (x2 <= x1) {
      // Same layer or backwards (cycles, self-updates): loop around the right side.
      var bend = Math.max(x1, pos[tDs].x + BOX_W) + 40;
      d = "M" + x1 + "," + y1 + " C" + bend + "," + y1 + " " + bend + "," + y2 + " " + (pos[tDs].x + BOX_W) + "," + y2;
    } else {
      var mid = (x1 + x2) / 2;
      d = "M" + x1 + "," + y1 + " C" + mid + "," + y1 + " " + mid + "," + y2 + " " + x2 + "," + y2;
    }
    var path = el("path", { "class": "edge k-" + e.kind, d: d });
    path.appendChild(el("title", {}, e.kind + (e.expression ? ": " + e.expression : "")));
    edgeLayer.appendChild(path);
    edgeNodes.push({ edge: e, node: path, sDs: sDs, tDs: tDs });
  });

  if (!graph.datasets.length) {
    document.getElementById("view-graph").appendChild(h("div", { "class": "empty", text: "No dataset was found. Check the coverage tab for what could not be analyzed." }));
  }

  // ------------------------------------------------------------------ pan and zoom
  var view = { x: 20, y: 20, k: 1 };
  function applyView() { viewport.setAttribute("transform", "translate(" + view.x + "," + view.y + ") scale(" + view.k + ")"); }
  function extent() {
    var maxX = 0, maxY = 0;
    graph.datasets.forEach(function (ds) {
      maxX = Math.max(maxX, pos[ds.id].x + BOX_W + 60);
      maxY = Math.max(maxY, pos[ds.id].y + boxHeight(ds));
    });
    return { w: maxX, h: maxY };
  }
  function fit() {
    var box = svg.getBoundingClientRect();
    var ext = extent();
    if (!ext.w || !box.width) { return; }
    view.k = Math.min(1.2, Math.max(0.1, Math.min((box.width - 40) / ext.w, (box.height - 60) / ext.h)));
    view.x = 20; view.y = 20;
    applyView();
  }
  function zoom(factor, cx, cy) {
    var box = svg.getBoundingClientRect();
    cx = cx === undefined ? box.width / 2 : cx;
    cy = cy === undefined ? box.height / 2 : cy;
    var k = Math.min(3, Math.max(0.08, view.k * factor));
    view.x = cx - (cx - view.x) * (k / view.k);
    view.y = cy - (cy - view.y) * (k / view.k);
    view.k = k;
    applyView();
  }
  function centerOn(x, y) {
    var box = svg.getBoundingClientRect();
    if (view.k < 0.6) { view.k = 0.9; }
    view.x = box.width / 2 - x * view.k;
    view.y = box.height / 3 - y * view.k;
    applyView();
  }
  var canvas = document.getElementById("view-graph");
  var drag = null;
  svg.addEventListener("pointerdown", function (ev) {
    drag = { x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y, moved: false };
    canvas.classList.add("dragging");
  });
  window.addEventListener("pointermove", function (ev) {
    if (!drag) { return; }
    var dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; }
    view.x = drag.vx + dx; view.y = drag.vy + dy;
    applyView();
  });
  window.addEventListener("pointerup", function () { canvas.classList.remove("dragging"); setTimeout(function () { drag = null; }, 0); });
  svg.addEventListener("click", function () { if (!drag || !drag.moved) { clearSelection(); } });
  svg.addEventListener("wheel", function (ev) {
    ev.preventDefault();
    var box = svg.getBoundingClientRect();
    zoom(ev.deltaY < 0 ? 1.12 : 1 / 1.12, ev.clientX - box.left, ev.clientY - box.top);
  }, { passive: false });
  document.getElementById("zoom-in").addEventListener("click", function () { zoom(1.25); });
  document.getElementById("zoom-out").addEventListener("click", function () { zoom(0.8); });
  document.getElementById("zoom-fit").addEventListener("click", fit);

  // ------------------------------------------------------------------ tracing
  var VALUE_KINDS = { direct: true, transform: true, aggregate: true };

  function walk(start, direction, valueOnly) {
    // Returns {nodeId: depth}; nodes are column ids, or dataset ids for control edges.
    var depth = {}; depth[start] = 0;
    var queue = [start];
    var edgesOn = [];
    while (queue.length) {
      var current = queue.shift();
      var next = [];
      if (direction === "up") {
        (inEdges[current] || []).forEach(function (e) { next.push([e, e.source]); });
        var ds = datasetOf(current);
        if (current !== ds) {
          (inDataset[ds] || []).forEach(function (e) { next.push([e, e.source]); });
          (inEdges[ds + "#*"] || []).forEach(function (e) { if (current !== ds + "#*") { next.push([e, e.source]); } });
        }
      } else {
        (outEdges[current] || []).forEach(function (e) {
          next.push([e, e.target]);
        });
        var own = datasetOf(current) + "#*";
        if (own !== current) { (outEdges[own] || []).forEach(function (e) { next.push([e, e.target]); }); }
      }
      next.forEach(function (pair) {
        if (valueOnly && !VALUE_KINDS[pair[0].kind]) { return; }
        edgesOn.push(pair[0]);
        var target = pair[1];
        if (depth[target] !== undefined) { return; }
        depth[target] = depth[current] + 1;
        if (datasets[target]) {
          // A control edge reaches the rows of a dataset: all of its columns are affected.
          if (direction === "down") {
            datasets[target].columns.forEach(function (c) {
              if (depth[c.id] === undefined) { depth[c.id] = depth[target]; queue.push(c.id); }
            });
          }
          return;
        }
        queue.push(target);
      });
    }
    return { depth: depth, edges: edgesOn };
  }

  function highlight(columnIds, edgeList, selected) {
    svg.classList.add("tracing");
    var activeDs = {};
    var edgeSet = new Set(edgeList);
    Object.keys(colNodes).forEach(function (id) {
      var on = columnIds[id] !== undefined;
      colNodes[id].classList.toggle("on", on);
      colNodes[id].classList.toggle("sel", id === selected);
      if (on) { activeDs[datasetOf(id)] = true; }
    });
    Object.keys(columnIds).forEach(function (id) { if (datasets[id]) { activeDs[id] = true; } });
    if (selected && datasets[selected]) { activeDs[selected] = true; }
    Object.keys(dsNodes).forEach(function (id) { dsNodes[id].classList.toggle("on", !!activeDs[id]); });
    edgeNodes.forEach(function (item) { item.node.classList.toggle("on", edgeSet.has(item.edge)); });
  }

  function clearSelection() {
    svg.classList.remove("tracing");
    Object.keys(colNodes).forEach(function (id) { colNodes[id].classList.remove("on", "sel"); });
    document.getElementById("detail").hidden = true;
    document.getElementById("main").classList.add("no-detail");
    if (location.hash) { history.replaceState(null, "", location.pathname + location.search); }
  }

  // ------------------------------------------------------------------ detail panel
  function panel(children) {
    var detail = document.getElementById("detail");
    detail.textContent = "";
    children.forEach(function (child) { if (child) { detail.appendChild(child); } });
    detail.hidden = false;
    document.getElementById("main").classList.remove("no-detail");
    detail.scrollTop = 0;
  }

  function header(title, sub) {
    return h("header", {}, [
      h("div", {}, [h("h2", { text: title }), h("p", { "class": "sub", text: sub })]),
      h("button", { "class": "close", "aria-label": "Close the details", text: "\u00d7", onclick: clearSelection })
    ]);
  }

  function columnLink(columnId) {
    var entry = columns[columnId];
    var label = entry ? entry.ds.name + "." + columnLabel(entry.col) : columnId;
    return h("button", { "class": "link", text: label, onclick: function () { selectColumn(columnId, true); } });
  }

  function datasetLink(datasetId) {
    var ds = datasets[datasetId];
    return h("button", { "class": "link", text: ds ? ds.name : datasetId, onclick: function () { selectDataset(datasetId, true); } });
  }

  function hopItem(e, otherId, otherIsSource) {
    var tx = transformations[e.transformation_id];
    var other = datasets[otherId] ? datasetLink(otherId) : columnLink(otherId);
    return h("li", { "class": "hop" }, [
      h("span", { "class": "badge k-" + e.kind, text: e.kind }),
      other,
      e.expression ? h("code", { text: e.expression }) : null,
      tx ? h("div", { "class": "where", text: where(tx.source_location) + ", " + tx.statement_kind.replace(/_/g, " ") }) : null
    ]);
  }

  function sqlBlock(txId) {
    var tx = transformations[txId];
    if (!tx) { return null; }
    var items = [h("div", { "class": "where", text: where(tx.source_location) + "\u2013" + tx.source_location.end_line }), h("pre", {}, [h("code", { text: tx.sql })])];
    (coverageByTx[txId] || []).forEach(function (c) { items.push(coverageItem(c)); });
    return h("div", {}, items);
  }

  function coverageItem(c) {
    return h("div", { "class": "cov-item" }, [
      h("span", { "class": "badge s-" + c.severity, text: c.severity }),
      h("strong", { text: c.code }),
      h("div", { "class": "note", text: c.message }),
      h("div", { "class": "where", text: where(c.location) })
    ]);
  }

  function selectColumn(columnId, pan) {
    var entry = columns[columnId];
    if (!entry) { return; }
    showTab("graph");
    var up = walk(columnId, "up"), down = walk(columnId, "down");
    var all = {};
    Object.keys(up.depth).forEach(function (k) { all[k] = up.depth[k]; });
    Object.keys(down.depth).forEach(function (k) { all[k] = down.depth[k]; });
    highlight(all, up.edges.concat(down.edges), columnId);
    history.replaceState(null, "", "#" + encodeURIComponent(columnId));
    var valueUp = walk(columnId, "up", true).depth;

    var origins = Object.keys(up.depth).filter(function (id) {
      return id !== columnId && !datasets[id] && !(inEdges[id] || []).length && !(inDataset[datasetOf(id)] || []).length;
    }).sort(function (a, b) { return up.depth[a] - up.depth[b] || (a < b ? -1 : 1); });
    var trail = Object.keys(up.depth).filter(function (id) { return id !== columnId && !datasets[id]; })
      .sort(function (a, b) { return up.depth[b] - up.depth[a] || (a < b ? -1 : 1); });
    var incoming = (inEdges[columnId] || []).slice();
    var controls = (inDataset[entry.ds.id] || []).slice();
    var outgoing = (outEdges[columnId] || []).slice();
    var txs = {};
    incoming.concat(controls).forEach(function (e) { txs[e.transformation_id] = true; });

    panel([
      header(columnLabel(entry.col), "Column of " + entry.ds.name),
      entry.col.data_type ? h("p", { "class": "note", text: "Type " + entry.col.data_type }) : null,
      h("h3", { text: "Provenance trail" }),
      trail.length
        ? h("ol", { "class": "trail" }, trail.map(function (id) {
            var how = valueUp[id] !== undefined ? null
              : h("span", { "class": "badge k-filter", title: "Decides which rows exist or match, not the value itself", text: "rows" });
            return h("li", {}, [h("span", { "class": "depth", text: String(up.depth[id]) }), h("span", {}, [how, columnLink(id)])]);
          }))
        : h("p", { "class": "note", text: "This column has no upstream lineage: it is an origin, a constant, or its sources were not analyzed." }),
      origins.length ? h("p", { "class": "note", text: origins.length + " origin column(s) at the start of the trail." }) : null,
      incoming.length ? h("h3", { text: "Derived from" }) : null,
      incoming.length ? h("ul", {}, incoming.map(function (e) { return hopItem(e, e.source, true); })) : null,
      controls.length ? h("h3", { text: "Rows decided by" }) : null,
      controls.length ? h("ul", {}, controls.map(function (e) { return hopItem(e, e.source, true); })) : null,
      outgoing.length ? h("h3", { text: "Feeds" }) : null,
      outgoing.length ? h("ul", {}, outgoing.map(function (e) { return hopItem(e, e.target, false); })) : null,
      Object.keys(txs).length ? h("h3", { text: "Source code" }) : null
    ].concat(Object.keys(txs).sort().map(sqlBlock)));
    revealColumn(columnId, pan);
  }

  function revealColumn(columnId, force) {
    // Keep the selected column visible once the detail panel has narrowed the canvas.
    var entry = columns[columnId];
    var box = svg.getBoundingClientRect();
    var x = view.x + (pos[entry.ds.id].x + BOX_W) * view.k;
    var y = view.y + columnY(columnId) * view.k;
    if (force || x > box.width - 20 || x < 0 || y < 0 || y > box.height) {
      centerOn(pos[entry.ds.id].x + BOX_W / 2, columnY(columnId));
    }
  }

  function selectDataset(datasetId, pan) {
    var ds = datasets[datasetId];
    if (!ds) { return; }
    showTab("graph");
    var all = {}; all[datasetId] = 0;
    ds.columns.forEach(function (c) { all[c.id] = 0; });
    highlight(all, [], datasetId);
    if (pan) { centerOn(pos[datasetId].x + BOX_W / 2, pos[datasetId].y + HEAD_H); }
    history.replaceState(null, "", "#" + encodeURIComponent(datasetId));
    var readers = graph.transformations.filter(function (t) { return t.sources.indexOf(datasetId) >= 0; });
    var writers = graph.transformations.filter(function (t) { return t.targets.indexOf(datasetId) >= 0; });
    var origin = { defined: "Defined in the analyzed code", catalog: "Described by the schema catalog", referenced: "Referenced only: defined outside the analyzed code" }[ds.origin];
    panel([
      header(ds.name, ds.id),
      h("p", { "class": "note", text: ds.kind + ". " + origin + "." }),
      h("h3", { text: ds.columns.length + " column(s)" }),
      h("ul", {}, ds.columns.map(function (c) { return h("li", { "class": "hop" }, [columnLink(c.id), c.data_type ? h("span", { "class": "where", text: " " + c.data_type }) : null]); })),
      writers.length ? h("h3", { text: "Written by" }) : null
    ].concat(writers.map(function (t) { return sqlBlock(t.id); }))
     .concat([readers.length ? h("h3", { text: "Read by" }) : null])
     .concat(readers.map(function (t) {
       return h("div", { "class": "hop" }, [h("span", { "class": "where", text: where(t.source_location) + ", " + t.statement_kind.replace(/_/g, " ") + " into " }), t.targets.length ? datasetLink(t.targets[0]) : null]);
     })));
  }

  // ------------------------------------------------------------------ search
  var search = document.getElementById("search");
  var results = document.getElementById("results");
  var index = [];
  graph.datasets.forEach(function (ds) {
    index.push({ id: ds.id, label: ds.name, hint: ds.kind, text: (ds.name + " " + ds.id).toLowerCase(), ds: true });
    ds.columns.forEach(function (c) {
      if (c.name === "*") { return; }
      index.push({ id: c.id, label: ds.name + "." + c.name, hint: "column", text: (ds.name + "." + c.name).toLowerCase(), ds: false });
    });
  });
  var active = -1, shown = [];
  function renderResults() {
    var q = search.value.trim().toLowerCase();
    results.textContent = "";
    if (!q) { results.hidden = true; search.setAttribute("aria-expanded", "false"); return; }
    shown = index.filter(function (item) { return item.text.indexOf(q) >= 0; })
      .sort(function (a, b) { return (a.label.toLowerCase().indexOf(q) - b.label.toLowerCase().indexOf(q)) || a.label.length - b.label.length; })
      .slice(0, 30);
    active = shown.length ? 0 : -1;
    if (!shown.length) {
      results.appendChild(h("li", { text: "No table or column matches \u201c" + search.value.trim() + "\u201d" }));
    }
    shown.forEach(function (item, i) {
      var li = h("li", { role: "option", "aria-selected": i === active ? "true" : "false" }, [h("span", { text: item.label }), h("small", { text: item.hint })]);
      li.addEventListener("mousedown", function (ev) { ev.preventDefault(); choose(item); });
      results.appendChild(li);
    });
    results.hidden = false;
    search.setAttribute("aria-expanded", "true");
  }
  function choose(item) {
    results.hidden = true;
    search.blur();
    if (item.ds) { selectDataset(item.id, true); } else { selectColumn(item.id, true); }
  }
  search.addEventListener("input", renderResults);
  search.addEventListener("focus", renderResults);
  search.addEventListener("blur", function () { results.hidden = true; });
  search.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      if (!shown.length) { return; }
      active = (active + (ev.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length;
      Array.prototype.forEach.call(results.children, function (li, i) { li.setAttribute("aria-selected", i === active ? "true" : "false"); });
    } else if (ev.key === "Enter" && active >= 0) {
      choose(shown[active]);
    } else if (ev.key === "Escape") {
      search.value = ""; renderResults(); search.blur();
    }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "/" && document.activeElement !== search) { ev.preventDefault(); search.focus(); }
    else if (ev.key === "Escape" && document.activeElement !== search) { clearSelection(); }
  });

  // ------------------------------------------------------------------ coverage view
  function renderCoverage() {
    var view = document.getElementById("view-coverage");
    var s = summary;
    var total = Math.max(1, s.statements);
    function seg(n, color) { return h("span", { style: "width:" + (100 * n / total) + "%;background:" + color }); }
    var rows = graph.coverage.map(function (c) {
      var tr = h("tr", { "class": c.transformation_id && transformations[c.transformation_id] ? "clickable" : "" }, [
        h("td", {}, [h("span", { "class": "badge s-" + c.severity, text: c.severity })]),
        h("td", { "class": "code", text: c.code }),
        h("td", { "class": "loc", text: where(c.location) }),
        h("td", { text: c.message })
      ]);
      if (c.transformation_id && transformations[c.transformation_id]) {
        tr.addEventListener("click", function () {
          var tx = transformations[c.transformation_id];
          if (tx.targets.length && datasets[tx.targets[0]]) { selectDataset(tx.targets[0], true); }
        });
      }
      return tr;
    });
    view.textContent = "";
    [
      h("h2", { text: s.percent_complete + "% of statements fully analyzed" }),
      h("p", { "class": "lede", text: "IvoTrace never guesses lineage. Everything below was skipped, approximated or recorded as unknown, with the file and line to look at. Statements that carry no lineage, such as GRANT or DROP, are counted as ignored." }),
      h("div", { "class": "meter", role: "img", "aria-label": s.complete + " complete, " + s.partial + " partial, " + s.failed + " failed, " + s.ignored + " ignored" },
        [seg(s.complete, "var(--trace)"), seg(s.partial, "var(--control)"), seg(s.failed, "var(--unknown)"), seg(s.ignored, "var(--rule)")]),
      h("div", { "class": "stats" }, [
        ["complete", s.complete], ["partial", s.partial], ["failed", s.failed], ["ignored", s.ignored], ["files", s.files]
      ].map(function (pair) { return h("div", {}, [h("strong", { text: String(pair[1]) }), h("small", { text: pair[0] })]); })),
      rows.length
        ? h("table", {}, [h("thead", {}, [h("tr", {}, ["Severity", "Reason", "Location", "Details"].map(function (t) { return h("th", { text: t }); }))]), h("tbody", {}, rows)])
        : h("p", { "class": "note", text: "Nothing to report: every statement was analyzed completely." })
    ].forEach(function (node) { view.appendChild(node); });
  }
  var problems = (summary.by_severity.warning || 0) + (summary.by_severity.error || 0);
  document.getElementById("cov-count").textContent = problems ? String(problems) : "";

  function showTab(name) {
    var graphTab = name === "graph";
    document.getElementById("tab-graph").setAttribute("aria-selected", String(graphTab));
    document.getElementById("tab-coverage").setAttribute("aria-selected", String(!graphTab));
    document.getElementById("view-graph").hidden = !graphTab;
    document.getElementById("view-coverage").hidden = graphTab;
    var main = document.getElementById("main");
    if (!graphTab) { document.getElementById("detail").hidden = true; main.classList.add("no-detail"); }
  }
  document.getElementById("tab-graph").addEventListener("click", function () { showTab("graph"); });
  document.getElementById("tab-coverage").addEventListener("click", function () { showTab("coverage"); });

  renderCoverage();
  applyView();
  requestAnimationFrame(function () {
    fit();
    var target = decodeURIComponent(location.hash.slice(1));
    if (columns[target]) { selectColumn(target, true); }
    else if (datasets[target]) { selectDataset(target, true); }
  });
})();
