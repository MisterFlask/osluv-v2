// Sort the comparison table by a column: click its heading, click again to
// reverse. A luminaire whose report has no value for the column stays at the
// bottom either way. Without this script the table is simply not sortable.
(function () {
  var table = document.querySelector(".compare table");
  if (!table || !table.tBodies.length) return;
  var body = table.tBodies[0];
  var headings = Array.prototype.slice.call(table.querySelectorAll("th[data-sort]"));

  function key(row, column, numeric) {
    var raw = row.cells[column].getAttribute("data-value") || "";
    if (raw === "") return null;
    if (!numeric) return raw.toLowerCase();
    var number = parseFloat(raw);
    return isNaN(number) ? null : number;
  }

  function sortBy(heading) {
    var column = Number(heading.getAttribute("data-col"));
    var numeric = heading.getAttribute("data-sort") === "number";
    var direction = heading.getAttribute("aria-sort") === "ascending" ? -1 : 1;
    var rows = Array.prototype.slice.call(body.rows);
    rows.sort(function (a, b) {
      var x = key(a, column, numeric);
      var y = key(b, column, numeric);
      if (x === null || y === null) return (x === null) - (y === null);
      return (x < y ? -1 : x > y ? 1 : 0) * direction;
    });
    rows.forEach(function (row) { body.appendChild(row); });
    headings.forEach(function (other) { other.removeAttribute("aria-sort"); });
    heading.setAttribute("aria-sort", direction === 1 ? "ascending" : "descending");
  }

  headings.forEach(function (heading) {
    var button = document.createElement("button");
    button.type = "button";
    while (heading.firstChild) button.appendChild(heading.firstChild);
    heading.appendChild(button);
    button.addEventListener("click", function () { sortBy(heading); });
  });
})();
