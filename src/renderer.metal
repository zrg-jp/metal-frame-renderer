#include <metal_stdlib>
#include <metal_raytracing>
using namespace metal;
using namespace raytracing;

struct Vertex {
    float4 p, n;
};
struct State {
    float4 a, b, c, x, y, z, albedo, surf;
};
struct Camera {
    float4 pos, right, up, back;
    uint width, height, spp, mode;
    float4 gate;
};
// Night lighting only. info.x selects the mode and info.y counts the lamps.
struct Lights {
    float4 position[4], color[4];
    uint4 info;
};
// Interpolating two object matrices can collapse an axis at a half turn.
float3 safeUnit(float3 x) {
    float n2 = dot(x, x);
    return n2 > 1.e-20f ? x * rsqrt(n2) : float3(0, 0, 1);
}
kernel void pose(const device Vertex *src [[buffer(0)]],
                 const device State *transforms [[buffer(1)]], device Vertex *dst [[buffer(2)]],
                 uint i [[thread_position_in_grid]]) {
    Vertex v = src[i];
    State s = transforms[uint(v.p.w)];
    float4 p = float4(v.p.xyz, 1);
    dst[i].p = float4(dot(s.a, p), dot(s.b, p), dot(s.c, p), v.p.w);
    dst[i].n = float4(safeUnit(float3(dot(s.x, v.n), dot(s.y, v.n), dot(s.z, v.n))), 0);
}
float sq(float x) {
    return x * x;
}
float pixelNoise(uint h) {
    h ^= h >> 16u;
    h *= 0x7feb352du;
    h ^= h >> 15u;
    h *= 0x846ca68bu;
    h ^= h >> 16u;
    return float(h >> 8u) * 0.000000059604644775f;
}
float2 disk(float2 q) {
    float a = q.x * 6.2831853f;
    return sqrt(q.y) * float2(cos(a), sin(a));
}
float3 planeU(float3 n) {
    return safeUnit(cross(n, abs(n.x) < .77f ? float3(1, 0, 0) : float3(0, 1, 0)));
}
float3 localV(float3 n, float2 xy) {
    float3 B = planeU(n);
    return B * xy.x + cross(n, B) * xy.y;
}
float3 film(float3 c) {
    // Compress bright reflections smoothly while preserving the saturated midtones.
    c = max(c, float3(0.f));
    const float p = max(c.x, max(c.y, c.z));
    if (p > .813f) {
        float y = 1 - .187f * .187f / (p - .626f);
        c *= y / p;
        c = mix(c, float3(y), 1 - 1 / (1 + .17f * (p - y)));
    }
    return saturate(c);
}
float3 srgb(float3 linear) {
    float3 c = max(float3(0), linear);
    return select(1.055f * pow(c, float3(1.f / 2.4f)) - .055f, 12.92f * c, c <= .0031308f);
}
struct Hit {
    float3 p, n;
    float d;
    uint idx;
};
Hit nearest(primitive_acceleration_structure accel, const device Vertex *v, float3 o, float3 dir,
            float limit) {
    intersector<triangle_data> rays;
    rays.assume_geometry_type(geometry_type::triangle);
    auto h = rays.intersect(ray(o, dir, .00048f, limit), accel);
    Hit r;
    r.d = -1;
    if (h.type == intersection_type::none)
        return r;
    uint i = h.primitive_id * 3;
    float2 st = h.triangle_barycentric_coord;
    float3 n =
        safeUnit(v[i].n.xyz * (1 - st.x - st.y) + v[i + 1].n.xyz * st.x + v[i + 2].n.xyz * st.y);
    r.n = dot(n, dir) > 0 ? -n : n;
    r.idx = uint(v[i].p.w);
    r.d = h.distance;
    r.p = o + dir * r.d;
    return r;
}
bool blocked(primitive_acceleration_structure accel, float3 x, float3 dir, float maxdist) {
    intersector<> rays;
    rays.assume_geometry_type(geometry_type::triangle);
    rays.accept_any_intersection(true);
    return rays.intersect(ray(x, dir, .0012f, maxdist), accel).type != intersection_type::none;
}
float boxLight(float3 R, float3 L, float2 sz, float blur) {
    float3 a = safeUnit(cross(L, float3(0, 0, 1)));
    float3 b = cross(a, L);
    float2 q = abs(float2(dot(R, a), dot(R, b))) - sz;
    return smoothstep(.25f, .65f, dot(R, L)) * (1.f - smoothstep(-blur, blur, max(q.x, q.y)));
}
float3 skyLight(float3 d, float rough) {
    float3 blue = float3(.71f, .82f, 1);
    float y = d.z;
    float3 radiance =
        mix(float3(.44f, .49f, .60f), float3(.025f, .036f, .08f), smoothstep(-.91f, -.24f, y));
    radiance = mix(radiance, blue * .235f, smoothstep(.15f, .9f, y));
    float blur = .014f + rough * rough * 1.55f;
    float power = 1.f / (1.f + rough * rough * 8);
    radiance +=
        power * (float3(5.52f, 5.28f, 4.94f) *
                     boxLight(d, safeUnit(float3(-.53f, -.49f, .81f)), float2(.34f, .245f), blur) +
                 float3(2.75f, 3.8f, 5.91f) *
                     boxLight(d, safeUnit(float3(.94f, -.41f, .46f)), float2(.116f, .418f), blur) +
                 float3(6.2f, 5.91f, 5.4f) *
                     boxLight(d, safeUnit(float3(.24f, .75f, .89f)), float2(.72f, .18f), blur) +
                 float3(1.5f, 2.24f, 3) *
                     boxLight(d, safeUnit(float3(-.78f, .48f, .1f)), float2(.17f, .68f), blur));
    return radiance;
}
float3 shadeReflection(Hit hit, State m, float3 incoming) {
    float3 base = m.albedo.rgb;
    float3 n = hit.n;
    float dif =
        .27f + .66f * saturate(dot(n, safeUnit(float3(-.55f, -.43f, .7f)))) + .34f * saturate(n.x);
    return base * (dif + m.surf.z) +
           skyLight(reflect(incoming, n), m.albedo.w) * (.042f + base * m.surf.x * .75f);
}
// A single glossy bounce, visibility rays and a short-range AO probe.
float3 illumination(primitive_acceleration_structure accel, const device State *mat,
                    const device Vertex *verts, Hit h, float3 direction, float4 rnd, float4 rndB) {
    float3 N = h.n, P = h.p + N * .00055f, V = -direction;
    State m = mat[h.idx];
    float3 base = m.albedo.rgb;
    float rough = m.albedo.w, metal = m.surf.x, coat = m.surf.y;
    // A broad key and a softer cool fill. The rim catches bevels from behind.
    float3 L0 = safeUnit(float3(-.59f, -.55f, .84f) - P * .041f);
    float pool = .77f + .32f * exp(-.023f * dot(P.xy, P.xy));
    float edge = 1.f - saturate(abs(dot(N, V)));
    float3 L1 = safeUnit(float3(.77f, -.45f, .4f) - P * .032f);
    float3 L2 = safeUnit(float3(.25f, .78f, .84f) - P * .069f);
    float3 lk = safeUnit(L0 + localV(L0, .405f * disk(rnd.xy)));
    float3 lf = safeUnit(L1 + localV(L1, .53f * disk(rnd.zw)));
    float3 A = localV(N, disk(rndB.xy)) + N * sqrt(1 - rndB.y);
    Hit occ = nearest(accel, verts, P, A, 2.31f);
    float ao = occ.d < 0 ? 1.f : 1.f - .92f * exp(-2.25f * occ.d);
    float3 bounceColor = occ.d < 0 ? float3(.0f) : mat[occ.idx].albedo.rgb * (1 - ao) * .144f;
    float difK = saturate(dot(N, L0) * .94f + .06f);
    float difF = saturate(dot(N, L1) * .925f + .075f);
    if (difK > 0 && blocked(accel, P, lk, 10.f))
        difK = 0;
    if (difF > 0 && blocked(accel, P, lf, 9.f))
        difF = 0;
    float difB = saturate(dot(N, L2));
    float3 indirect = mix(float3(.46f, .428f, .398f), float3(.241f, .27f, .32f), N.z * .5f + .5f);
    float3 light = indirect * (.24f + .76f * ao) + bounceColor +
                   difK * float3(.738f, .658f, .542f) + difF * float3(.243f, .293f, .41f) +
                   difB * float3(.39f, .37f, .377f) * ao;
    float3 R = reflect(direction, N);
    float3 rr = safeUnit(R + localV(R, disk(rndB.zw) * rough * rough * 1.4f));
    float3 reflected = skyLight(R, rough);
    float blur = sq(rough) + .027f;
    float sharp = pow(saturate(dot(R, L0)), 1.45f / blur);
    float crown = pow(saturate(dot(R, L2)), 2.8f / blur);
    float stripe = pow(saturate(dot(R, L1)), 2.55f / blur);
    reflected = reflected * 1.2f +
                pool * (sharp * float3(2.16f, 1.97f, 1.74f) + crown * float3(3.87f, 3.68f, 3.24f) +
                        stripe * float3(.83f, 1.23f, 1.92f));
    if (rough < .49f) {
        Hit h2 = nearest(accel, verts, P, rr, 6.1f);
        if (h2.d > 0) {
            reflected = mix(reflected, shadeReflection(h2, mat[h2.idx], rr), .88f);
        }
    }
    float3 F = mix(float3(.037f + .021f * coat), base, metal);
    float grazing = pow(1 - saturate(dot(N, V)), 5.f);
    F = mix(F, float3(1), grazing * (1 - rough * .76f));
    float3 tint = 1.f + .074f * float3(-tanh(P.x * .64f), 0.f, tanh(P.x * .64f));
    float3 outColor = base * (1 - metal) * light * (1 - F) * pool * tint +
                      reflected * F * (.71f + .24f * ao) + base * m.surf.z;
    return outColor +
           pow(edge, 3.f) * (.024f + coat * .34f) * saturate(N.z + .4f) * float3(.95f, 1.f, 1.15f);
}
// Night lighting (--lighting night): emissive objects are the only direct lights.
// Each lamp is a sphere (center, radius in position) that radiates color.
float3 nightSky(float3 d, float rough) {
    float3 radiance = float3(.022f, .032f, .065f) + .05f * max(d.z, 0.f) * float3(.3f, .45f, 1.f);
    // A faint cool strip in a fixed world direction keeps rim silhouettes from vanishing. It stays
    // in the world frame, so it is high on the left only for the default camera pose.
    float blur = .02f + rough * rough * 1.4f;
    float power = 1.f / (1.f + rough * rough * 8);
    float3 a = safeUnit(float3(-.45f, -.6f, .66f));
    float3 u = safeUnit(cross(a, float3(0, 0, 1)));
    float3 v = cross(u, a);
    float2 q = abs(float2(dot(d, u), dot(d, v))) - float2(.3f, .1f);
    float strip = smoothstep(.25f, .65f, dot(d, a)) * (1.f - smoothstep(-blur, blur, max(q.x, q.y)));
    return radiance + power * float3(.35f, .5f, 1.f) * strip;
}
// `lit` is 0 or 1 (occluded or not). The cosine of the incidence angle is applied only here, so
// direct light and its mirror image in shadeReflectionNight() agree. safeUnit() keeps the point
// at the center of a non-convex lamp's bounding sphere (d2 == 0) from becoming 0 * inf = NaN.
float3 lampPower(constant Lights &lights, uint i, float3 P, float3 n, float lit) {
    float3 v = lights.position[i].xyz - P;
    float d2 = dot(v, v), r = lights.position[i].w;
    return lights.color[i].rgb *
           (2.5f * lit * saturate(dot(n, safeUnit(v))) / (max(d2 - r * r * .5f, 0.f) + .3f));
}
// The visible surface of a lamp. Its limb keeps the warm material color and its center heats up
// toward a cream-white that the film curve then compresses. `facing` is the cosine of the view
// angle. The bloom passes pick up this over-bright core.
float3 lampRadiance(float3 base, float emission, float facing) {
    float heat = smoothstep(.45f, 1.f, facing);
    float3 warm = base * emission * mix(.62f, 1.18f, pow(facing, .8f));
    float3 white = float3(1.f, .82f, .5f) * emission * (3.f * heat * heat * heat);
    return warm * (1.f + .9f * heat) + white;
}
float3 shadeReflectionNight(Hit hit, State m, float3 incoming, constant Lights &lights) {
    float3 base = m.albedo.rgb;
    if (m.surf.z >= .5f)
        return base * m.surf.z;
    float3 direct = float3(.03f, .04f, .08f);
    for (uint i = 0; i < lights.info.y; i++)
        direct += lampPower(lights, i, hit.p, hit.n, 1.f);
    return base * direct +
           nightSky(reflect(incoming, hit.n), m.albedo.w) * (.04f + base * m.surf.x * .75f);
}
float3 illuminationNight(primitive_acceleration_structure accel, const device State *mat,
                         const device Vertex *verts, constant Lights &lights, Hit h,
                         float3 direction, float4 rnd, float4 rndB) {
    float3 N = h.n, P = h.p + N * .00055f, V = -direction;
    State m = mat[h.idx];
    float3 base = m.albedo.rgb;
    float rough = m.albedo.w, metal = m.surf.x, coat = m.surf.y;
    if (m.surf.z >= .5f) // a lamp, hotter at its center than at the limb
        return lampRadiance(base, m.surf.z, saturate(dot(N, V)));
    float edge = 1.f - saturate(abs(dot(N, V)));
    float3 R = reflect(direction, N);
    float blur = sq(rough) + .027f;
    // Each lamp casts one soft shadow ray toward a point on its visible cap.
    float3 key = 0, glint = 0;
    for (uint i = 0; i < lights.info.y; i++) {
        float3 C = lights.position[i].xyz;
        float r = lights.position[i].w;
        float3 toC = safeUnit(C - P);
        // The third and fourth lamps reuse the two random pairs, so shift them to decorrelate shadows.
        float2 u = (i & 1) ? rnd.zw : rnd.xy;
        float2 dk = .9f * disk(i >= 2 ? fract(u.yx + .5f) : u);
        float3 sp = C + r * safeUnit(-toC * sqrt(max(1.f - dot(dk, dk), .01f)) + localV(toC, dk));
        float3 toS = safeUnit(sp - P);
        // Back-facing lamps get no shadow ray. The ray stops short of the lamp's cap.
        float lit = dot(N, toC) > 0 ? 1.f : 0.f;
        float dist = length(sp - P);
        if (lit > 0 && blocked(accel, P, toS, dist - min(.03f, dist * .1f)))
            lit = 0;
        key += lampPower(lights, i, P, N, lit);
        // The glossy highlight of a lamp on surfaces too rough for the traced bounce.
        if (rough >= .49f && lit > 0)
            glint += lights.color[i].rgb * pow(saturate(dot(R, toS)), 2.2f / blur);
    }
    float3 A = localV(N, disk(rndB.xy)) + N * sqrt(1 - rndB.y);
    Hit occ = nearest(accel, verts, P, A, 2.31f);
    float ao = occ.d < 0 ? 1.f : 1.f - .92f * exp(-2.25f * occ.d);
    float3 bounceColor = float3(0);
    if (occ.d >= 0) {
        State om = mat[occ.idx];
        bounceColor = om.albedo.rgb * (1 - ao) * (om.surf.z >= .5f ? om.surf.z * .5f : .05f);
    }
    float3 L2 = safeUnit(float3(-.3f, .78f, .6f));
    float difB = saturate(dot(N, L2) * .6f + .4f);
    float3 indirect = mix(float3(.0102f, .012f, .018f), float3(.009f, .0138f, .0315f), N.z * .5f + .5f);
    float3 light = indirect * (.3f + .7f * ao) + bounceColor + key +
                   difB * float3(.02f, .028f, .06f) * ao;
    float3 rr = safeUnit(R + localV(R, disk(rndB.zw) * rough * rough * 1.4f));
    float3 reflected = nightSky(R, rough);
    if (rough < .49f) {
        Hit h2 = nearest(accel, verts, P, rr, 6.1f);
        if (h2.d > 0)
            reflected = mix(reflected, shadeReflectionNight(h2, mat[h2.idx], rr, lights), .88f);
    } else {
        reflected += glint * .176f;
    }
    float3 F = mix(float3(.037f + .021f * coat), base, metal);
    float grazing = pow(1 - saturate(dot(N, V)), 5.f);
    F = mix(F, float3(1), grazing * (1 - rough * .76f));
    float3 outColor = base * (1 - metal) * light * (1 - F) + reflected * F * (.71f + .24f * ao) +
                      base * m.surf.z;
    return outColor + pow(edge, 3.f) * (.01f + coat * .12f) * saturate(N.z + .4f) *
                          float3(.4f, .55f, 1.f);
}
// Each shutter pass uses a disjoint portion of the same sample sequence.
kernel void trace(primitive_acceleration_structure accel [[buffer(0)]],
                  const device State *mat [[buffer(1)]], const device Vertex *vert [[buffer(2)]],
                  constant Camera &c [[buffer(3)]], device float4 *out [[buffer(4)]],
                  device float4 *guide [[buffer(5)]], constant Lights &lights [[buffer(6)]],
                  uint3 tid [[thread_position_in_grid]], uint3 grid [[threads_per_grid]]) {
    uint2 id = tid.xy;
    uint index = id.x + id.y * c.width;
    float2 res = float2(c.width, c.height);
    float3 rgb = 0, normal = 0;
    float depth = 0;
    float4 seed1 = float4(pixelNoise(index * 11 + 3), pixelNoise(index * 11 + 1),
                          pixelNoise(index * 11 + 7), pixelNoise(index * 11 + 2));
    float4 seed2 = float4(pixelNoise(index * 11 + 4), pixelNoise(index * 11 + 6),
                          pixelNoise(index * 11 + 8), pixelNoise(index * 11 + 9));
    float4 seed3 = float4(pixelNoise(index * 11 + 10), pixelNoise(index * 11 + 11),
                          pixelNoise(index * 11 + 5), pixelNoise(index * 11 + 13));
    // ADR-20261226-0042. Interleave the same exposure's samples across
    // the depth of the grid (one thread or one SIMD group per pixel).
    for (uint i = c.mode * c.spp + tid.z; i < (c.mode + 1) * c.spp; i += grid.z) {
        float4 a = fract(seed1 + float(i) * float4(.75487767f, .56984029f, .38196601f, .8191725f));
        float4 b = fract(seed2 + float(i) * float4(.655315f, .2467972f, .75487767f, .56984029f));
        float4 e = fract(seed3 + float(i) * float4(.75487767f, .56984029f, .655315f, .2467972f));
        // ADR-20261220-0514. The sensor width is also the unit of vertical shift.
        float2 uv = (float2(id) + a.xy - .5f * res) / float(c.width);
        float2 xy = (uv * c.gate.z + c.gate.xy) * (c.right.w / c.pos.w);
        float3 d = xy.x * c.right.xyz - xy.y * c.up.xyz - c.back.xyz;
        float2 lens = disk(a.zw) * (c.back.w > 0 ? .0005f * c.pos.w / c.back.w : 0.f);
        float3 offset = c.right.xyz * lens.x + c.up.xyz * lens.y;
        // Dividing the aperture offset keeps large focus distances out of dot(d,d).
        d = safeUnit(d - offset / c.up.w);
        Hit h = nearest(accel, vert, c.pos.xyz + offset, d, 155.f);
        if (h.d > 0) {
            normal += h.n;
            depth += h.d;
            rgb += lights.info.x ? illuminationNight(accel, mat, vert, lights, h, d, b, e)
                                 : illumination(accel, mat, vert, h, d, b, e);
        } else {
            rgb += lights.info.x ? nightSky(d, .3f) : float3(.78f, .84f, .96f);
            depth += 120;
        }
    }
    if (grid.z > 1) {
        rgb = simd_sum(rgb);
        normal = simd_sum(normal);
        depth = simd_sum(depth);
        // Only one lane reads and updates the previous exposure.
        if (tid.z != 0)
            return;
    }
    float4 sample = float4(rgb / float(c.spp), 1);
    float4 G = float4(normal, depth) / float(c.spp);
    if (c.mode > 0) {
        sample = mix(out[index], sample, 1.f / (c.mode + 1.f));
        G = mix(guide[index], G, 1.f / (c.mode + 1.f));
    }
    out[index] = sample;
    guide[index] = G;
}
// Night bloom (--lighting night only). The bright parts of the HDR image are box-filtered into a
// few coarse levels, each blurred by a separable Gaussian, and summed back in before the film
// curve. A level k averages blocks of `scale[k]` pixels, which grows with the image width, so
// the halo keeps its size relative to the frame at any resolution.
struct Bloom {
    uint4 size;        // x, y: full size. z: night flag. w: level being processed
    uint4 dim[5];      // x, y: size of each level
    float4 level[5];   // x: block size in pixels, y: weight of the level
    float4 blur;       // x: sigma in level pixels
};
float3 brightPass(float3 c) {
    // A knee above the white point of the film. The clamp keeps a stray sample from becoming a
    // permanent flare.
    c = clamp(c, float3(0.f), float3(24.f));
    float p = max(c.x, max(c.y, c.z));
    return p > 1.e-4f ? c * (max(p - .75f, 0.f) / p) : float3(0.f);
}
kernel void bloomDown(const device float4 *src [[buffer(0)]], device float4 *dst [[buffer(1)]],
                      constant Bloom &b [[buffer(2)]], uint2 id [[thread_position_in_grid]]) {
    uint k = b.size.w;
    uint2 dim = b.dim[k].xy;
    if (id.x >= dim.x || id.y >= dim.y)
        return;
    float s = b.level[k].x;
    // Cover the block [id * s, (id + 1) * s) with unit-weighted source pixels.
    int2 lo = int2(float2(id) * s), hi = min(int2(float2(id + 1) * s + .999f), int2(b.size.xy));
    hi = max(hi, lo + 1);
    float3 sum = 0;
    for (int y = lo.y; y < hi.y; y++)
        for (int x = lo.x; x < hi.x; x++)
            sum += brightPass(src[min(uint(y), b.size.y - 1) * b.size.x + min(uint(x), b.size.x - 1)].rgb);
    dst[id.y * dim.x + id.x] = float4(sum / float((hi.x - lo.x) * (hi.y - lo.y)), 0);
}
// b.blur.y is 0 for the horizontal pass and 1 for the vertical one.
kernel void bloomBlur(const device float4 *src [[buffer(0)]], device float4 *dst [[buffer(1)]],
                      constant Bloom &b [[buffer(2)]], uint2 id [[thread_position_in_grid]]) {
    uint k = b.size.w;
    int2 dim = int2(b.dim[k].xy);
    if (int(id.x) >= dim.x || int(id.y) >= dim.y)
        return;
    int2 axis = b.blur.y > .5f ? int2(0, 1) : int2(1, 0);
    float sigma = b.blur.x;
    int radius = int(ceil(3.f * sigma));
    float3 sum = 0;
    float norm = 0;
    for (int t = -radius; t <= radius; t++) {
        int2 q = clamp(int2(id) + axis * t, int2(0), dim - 1);
        float w = exp2(-float(t * t) / (2.f * sigma * sigma) * 1.442695f);
        sum += w * src[q.y * dim.x + q.x].rgb;
        norm += w;
    }
    dst[id.y * dim.x + id.x] = float4(sum / norm, 0);
}
// Bilinear read of a bloom level at the center of full-resolution pixel `o`.
float3 bloomAt(const device float4 *lvl, uint2 dim, float scale, int2 o) {
    float2 p = (float2(o) + .5f) / scale - .5f;
    float2 f = floor(p), t = p - f;
    int2 a = clamp(int2(f), int2(0), int2(dim) - 1), c = clamp(int2(f) + 1, int2(0), int2(dim) - 1);
    float3 s00 = lvl[a.y * dim.x + a.x].rgb, s10 = lvl[a.y * dim.x + c.x].rgb;
    float3 s01 = lvl[c.y * dim.x + a.x].rgb, s11 = lvl[c.y * dim.x + c.x].rgb;
    return mix(mix(s00, s10, t.x), mix(s01, s11, t.x), t.y);
}
kernel void bloomSum(const device float4 *l0 [[buffer(0)]], const device float4 *l1 [[buffer(1)]],
                     const device float4 *l2 [[buffer(2)]], const device float4 *l3 [[buffer(3)]],
                     const device float4 *l4 [[buffer(4)]], device float4 *glow [[buffer(5)]],
                     constant Bloom &b [[buffer(6)]], uint2 id [[thread_position_in_grid]]) {
    if (id.x >= b.size.x || id.y >= b.size.y)
        return;
    int2 o = int2(id);
    float3 sum = bloomAt(l0, b.dim[0].xy, b.level[0].x, o) * b.level[0].y +
                 bloomAt(l1, b.dim[1].xy, b.level[1].x, o) * b.level[1].y +
                 bloomAt(l2, b.dim[2].xy, b.level[2].x, o) * b.level[2].y +
                 bloomAt(l3, b.dim[3].xy, b.level[3].x, o) * b.level[3].y +
                 bloomAt(l4, b.dim[4].xy, b.level[4].x, o) * b.level[4].y;
    glow[id.y * b.size.x + id.x] = float4(sum, 0);
}
kernel void finish(const device float4 *src [[buffer(0)]], const device float4 *guide [[buffer(1)]],
                   device uchar4 *target [[buffer(2)]], constant Camera &c [[buffer(3)]],
                   const device float4 *glow [[buffer(4)]], constant Bloom &bloom [[buffer(5)]],
                   uint2 id [[thread_position_in_grid]]) {
    uint k = id.y * c.width + id.x;
    // Studio lighting keeps its own path so that its output is unchanged.
    const bool night = bloom.size.z != 0;
    float3 hdr = src[k].rgb;
    if (night)
        hdr += glow[k].rgb;
    float3 ref = film(hdr);
    float4 g = guide[k];
    float3 color = 0;
    float sum = 0;
    // Small cross-bilateral reconstruction, using first-hit depth and normal as guides.
    for (int j = -3; j <= 3; j++)
        for (int i = -3; i <= 3; i++) {
            int2 uv = clamp(int2(id) + int2(i, j), int2(0), int2(c.width - 1, c.height - 1));
            uint o = uv.y * c.width + uv.x;
            float3 hdrO = src[o].xyz;
            if (night)
                hdrO += glow[o].rgb;
            float3 other = film(hdrO);
            float4 diff = g - guide[o];
            float3 col = ref - other;
            float w = exp2(-.225f * float(i * i + j * j) - dot(diff.xyz, diff.xyz) * 29.f -
                           min(170.f * diff.w * diff.w, 30.f) - dot(col, col) * 16.f);
            color += w * other;
            sum += w;
        }
    float3 res = srgb(mix(color / sum, ref, .16f));
    res = mix(float3(dot(res, float3(.24f, .63f, .13f))), res, 1.085f);
    float grain = (pixelNoise(k + 1698) - .5f) * 1.11f;
    target[k] = uchar4(uchar3(clamp(255.f * res + .5f + grain, 0.f, 255.f)), 255);
}
