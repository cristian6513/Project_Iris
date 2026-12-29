/** «1 aviso», «2 avisos»: a count with its noun, whatever Core sent as the count. */
export function countOf(count, one, many = `${one}s`) {
    const number = Number(count) || 0;
    return `${number} ${number === 1 ? one : many}`;
}
