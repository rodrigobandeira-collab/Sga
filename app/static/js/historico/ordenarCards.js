document.addEventListener("DOMContentLoaded", () => {
  const cards = Array.from(document.querySelectorAll(".card"));
  const container = cards[0]?.parentElement;

  function parseDuracao(texto) {
    if (!texto) return 0;
    let total = 0;
    const dias = texto.match(/(\d+)d/);
    const horas = texto.match(/(\d+)h/);
    const mins = texto.match(/(\d+)min/);
    if (dias) total += parseInt(dias[1]) * 86400;
    if (horas) total += parseInt(horas[1]) * 3600;
    if (mins) total += parseInt(mins[1]) * 60;
    return total;
  }

  const ordenados = cards.sort((a, b) => {
    const durA = parseDuracao(a.querySelector(".etapa-atual b + b")?.textContent);
    const durB = parseDuracao(b.querySelector(".etapa-atual b + b")?.textContent);
    return durB - durA; // maior primeiro
  });

  ordenados.forEach(card => container.appendChild(card));
});