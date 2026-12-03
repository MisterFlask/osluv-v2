// Sorting for the comparison of reports on the index.
//
// The page is complete without this: the table arrives in its published
// order, newest first. Here each column heading becomes a button. The first
// press sorts by that column, the second reverses it, the third returns to
// the published order. Figures start largest first, names start at A.
// Lamps whose report gives no figure for the column always come last.

(function () {
  "use strict";

  var table = document.querySelector("table.reports");
  if (!table || !table.tHead || !table.tBodies.length) return;

  var body = table.tBodies[0];
  var headings = Array.prototype.slice.call(table.tHead.rows[0].cells);
  var published = Array.prototype.slice.call(body.rows);
  var sortedBy = -1; // column index, or -1 for the published order
  var ascending = false;

  // What a row is sorted on in a column: its name, or its figure.
  function key(row, column) {
    var cell = row.cells[column];
    if (column === 0) return cell.querySelector(".name").textContent.trim().toLowerCase();
    return cell.hasAttribute("data-value") ? parseFloat(cell.getAttribute("data-value")) : null;
  }

  function compare(column) {
    return function (a, b) {
      var x = key(a, column), y = key(b, column);
      if (x === null || y === null) return (x === null) - (y === null);
      var order = typeof x === "string" ? x.localeCompare(y) : x - y;
      return ascending ? order : -order;
    };
  }

  function show() {
    var rows = published.slice();
    if (sortedBy !== -1) rows.sort(compare(sortedBy));
    rows.forEach(function (row) { body.appendChild(row); });

    headings.forEach(function (heading, column) {
      if (column === sortedBy) heading.setAttribute("aria-sort", ascending ? "ascending" : "descending");
      else heading.removeAttribute("aria-sort");
    });
    published.forEach(function (row) {
      Array.prototype.forEach.call(row.cells, function (cell, column) {
        cell.classList.toggle("sorted", column === sortedBy);
      });
    });
  }

  headings.forEach(function (heading, column) {
    if (heading.classList.contains("links")) return; // nothing to sort by
    var startsAscending = column === 0;
    var button = document.createElement("button");
    button.type = "button";
    while (heading.firstChild) button.appendChild(heading.firstChild);
    heading.appendChild(button);

    button.addEventListener("click", function () {
      if (sortedBy !== column) {
        sortedBy = column;
        ascending = startsAscending;
      } else if (ascending === startsAscending) {
        ascending = !startsAscending;
      } else {
        sortedBy = -1;
      }
      show();
    });
  });
})();
