const transpose = (r) => r.map((_, i) => r.map((row) => row[i]))
const vertex = `
attribute vec3 pos, normal, pigment;
uniform mat3 turn;
uniform vec3 offset;
uniform vec2 scale;
uniform float selected;
varying vec3 N, base;
void main(){
  vec3 p=turn*(pos*.00001)+offset;
  gl_Position=vec4(p.xy*scale,-p.z*2.,1.-p.z/.94);
  N=turn*normal;
  base=mix(pigment,vec3(.13,.91,.88),selected*.78);
}`
const fragment = `
precision highp float;
varying vec3 N, base;
uniform float pick;
void main(){
  if (pick>0.) {gl_FragColor=vec4(pick/255.,0.,0.,1.);return;}
  vec3 n=normalize(N);
  float key=max(0.,dot(n,normalize(vec3(-.4,.68,.86))));
  float fill=max(0.,dot(n,normalize(vec3(.85,.27,.28))));
  float rim=pow(1.-max(0.,n.z),3.);
  vec3 light=vec3(.48,.50,.56)+key*vec3(.56,.54,.48)+fill*vec3(.22,.24,.29)+.09*n.y;
  vec3 spec=vec3(1.,.95,.85)*pow(max(dot(n,normalize(vec3(-.27,.4,1.))),0.),26.)*.18;
  vec3 edge=mix(vec3(.16,.26,.41),vec3(.85,.63,.4),max(0.,n.x)) * rim;
  gl_FragColor=vec4(base*light+spec+edge,1.);
}`

export function renderer(canvas, bytes) {
  const gl = canvas.getContext('webgl', { alpha: true, antialias: true, premultipliedAlpha: true })
  if (!gl) return null
  const program = gl.createProgram()
  for (const [type, src] of [
    [gl.VERTEX_SHADER, vertex],
    [gl.FRAGMENT_SHADER, fragment],
  ]) {
    const shader = gl.createShader(type)
    gl.shaderSource(shader, src)
    gl.compileShader(shader)
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader))
    gl.attachShader(program, shader)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
  gl.bufferData(gl.ARRAY_BUFFER, bytes, gl.STATIC_DRAW)
  for (const [name, type, normalized, start] of [
    ['pos', gl.SHORT, false, 0],
    ['normal', gl.BYTE, true, 6],
    ['pigment', gl.UNSIGNED_BYTE, true, 9],
  ]) {
    const i = gl.getAttribLocation(program, name)
    gl.enableVertexAttribArray(i)
    gl.vertexAttribPointer(i, 3, type, normalized, 12, start)
  }
  const u = Object.fromEntries(
    ['scale', 'turn', 'offset', 'pick', 'selected'].map((n) => [n, gl.getUniformLocation(program, n)]),
  )
  gl.enable(gl.DEPTH_TEST)
  gl.disable(gl.DITHER)
  return function drawMesh(links, factor, hit, selected, ratio) {
    gl.viewport(0, 0, canvas.width, canvas.height)
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    gl.uniform2f(u.scale, (factor * canvas.height) / canvas.width, factor)
    for (const l of links) {
      gl.uniform3fv(u.offset, l.loc)
      gl.uniformMatrix3fv(u.turn, false, transpose(l.r).flat())
      gl.uniform1f(u.pick, hit ? l.index + 2 : 0)
      gl.uniform1f(u.selected, l.index === selected ? 1 : 0)
      gl.drawArrays(gl.TRIANGLES, l.start, l.count)
    }
    if (hit) {
      const value = new Uint8Array(4)
      gl.readPixels(
        Math.floor(hit[0] * ratio),
        canvas.height - 1 - Math.floor(hit[1] * ratio),
        1,
        1,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        value,
      )
      return value[0] - 2
    }
  }
}
