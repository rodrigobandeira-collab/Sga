const agendaUrl = "{{ url_for('agenda') }}";
const filtroOrientador = "{{ filtro_orientador }}";

document.getElementById('btn-filtrar').addEventListener('click', function () {
    let orientador = filtroOrientador || document.getElementById('select-orientador').value;
    const busca = document.getElementById('input-busca').value;
    const data = document.getElementById('calendar').value;

    const params = new URLSearchParams();
    if (orientador) params.append('orientador', orientador);
    if (busca) params.append('busca', busca);
    if (data) params.append('data', data);

    window.location.href = `${agendaUrl}?${params.toString()}`;
});
