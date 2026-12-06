<script>
  // Placeholder: Task 11 builds the queue list.
  let { live, coord } = $props()

  const name = $derived(live.state?.rooms[coord]?.name ?? '')
</script>

<h1>Queue</h1>
<p>{name}</p>
<a href="#/">Back to rooms</a>
