<script>
  // Placeholder: Task 10 builds the room cards.
  let { live } = $props()

  const rooms = $derived(
    Object.values(live.state?.rooms ?? {}).sort((a, b) => a.name.localeCompare(b.name)),
  )
</script>

<h1>Rooms</h1>
<ul>
  {#each rooms as room (room.uuid)}
    <li>{room.name}</li>
  {/each}
</ul>
