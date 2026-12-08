// Sorting for the comparison of reports on the index.
//
// The page is complete without this: the table arrives in its published
// order, newest first. Here each column heading becomes a button. The first
// press sorts by that column, the second reverses it, the third returns to
// the published order. Figures, dates and revisions start largest or
// latest first; names start at A. Lamps with nothing in the column (no
// figure in the report, no maker recorded) always come last.

(function () {
  "use strict";

  var table = document.querySelector("table.reports");
  if (!table || !table.tHead || !table.tBodies.length) return;

  var body = table.tBodies[0];
  var headings = Array.prototype.slice.call(table.tHead.rows[0].cells);
  var published = Array.prototype.slice.call(body.rows);
  var sortedBy = -1; // column index, or -1 for the published order
  var ascending = false;

  // What a row is sorted on in a column: the lamp's name, a name the cell
  // gives (data-text), a figure as the report prints it (data-value), or a
  // number that stands for what the cell shows, such as a date (data-order).
  function key(row, column) {
    var cell = row.cells[column];
    if (column === 0) return cell.querySelector(".name").textContent.trim().toLowerCase();
    if (cell.hasAttribute("data-text")) return cell.getAttribute("data-text").trim().toLowerCase() || null;
    var number = cell.getAttribute("data-value") || cell.getAttribute("data-order");
    return number ? parseFloat(number) : null;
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
  }

  headings.forEach(function (heading, column) {
    if (heading.classList.contains("links")) return; // nothing to sort by
    var startsAscending = heading.classList.contains("lamp") || heading.classList.contains("maker");
    var button = document.createElement("button");
    button.type = "button";
    // The heading's explanation stays beside the button rather than in it,
    // so it is not read out as part of the button's name; the button points
    // at it instead.
    var tip = heading.querySelector(".tip");
    while (heading.firstChild) button.appendChild(heading.firstChild);
    heading.appendChild(button);
    if (tip) {
      heading.appendChild(tip);
      button.setAttribute("aria-describedby", tip.id);
      heading.removeAttribute("aria-describedby");
    }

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
