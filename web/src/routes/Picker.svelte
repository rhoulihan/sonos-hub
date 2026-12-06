<script>
  // Placeholder: Task 11 builds the Favorites and Radio tabs.
  let { live, coord } = $props()

  const name = $derived(live.state?.rooms[coord]?.name ?? '')
</script>

<h1>Music</h1>
<p>{name}</p>
<a href="#/">Back to rooms</a>
