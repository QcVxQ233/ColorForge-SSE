R"HLSL(
// Port of studio.paint and studio.fabric for conventional Skyrim lighting.
// Keep dye calculations in encoded sRGB space and normals in linear space.
cbuffer Recipe : register(b0)
{
    float4 dye;        // sRGB and strength
    float4 surface;    // roughness, metallic, specular, reflection
    float4 detail;     // folds, grain, normal strength, transfer strength
    float4 transform;  // cosine, sine, inverse scale, grain frequency in radians
    float4 mip;
    uint4 dimensions;  // diffuse width/height, normal width/height
    uint4 flags;       // Present = 1, sRGB view = 2, XY normal = 4, signed = 8
    uint preset;
    uint replace;
};
Texture2D<float4> originalColor : register(t0);
Texture2D<float4> originalNormal : register(t1);
Texture2D<float4> fabricColor : register(t2);
Texture2D<float4> fabricNormal : register(t3);
SamplerState wrapSampler : register(s0);
RWStructuredBuffer<float4> writeStats : register(u0);
StructuredBuffer<float4> stats : register(t4);
RWTexture2D<unorm float4> outputMap : register(u1);

float3 encoded(float3 value, uint format)
{
    if ((format & 2u) == 0u) return value;
    return value <= 0.0031308 ? value * 12.92 : 1.055 * pow(abs(value), 1.0/2.4) - 0.055;
}

float2 rotateUV(float2 v)
{
    return float2(v.x * transform.x + v.y * transform.y,
                  v.y * transform.x - v.x * transform.y);
}

float2 tiled(float2 uv)
{
    return rotateUV(uv - 0.5) * transform.z + 0.5;
}

float luminance(float3 value)
{
    return round(saturate(dot(value, float3(0.299, 0.587, 0.114))) * 255.0);
}

float4 sourceColor(float2 uv)
{
    float4 base = originalColor.SampleLevel(wrapSampler, uv, mip.x);
    return float4(encoded(base.rgb, flags.x), base.a);
}

float4 transfer(float2 uv, float cut)
{
    float4 base = sourceColor(uv);
    if (flags.z != 0) {
        float4 tile = fabricColor.SampleLevel(wrapSampler, tiled(uv), mip.z);
        float3 rgb = encoded(tile.rgb, flags.z);
        if (replace != 0) {
            // Replace RGB only. Coverage always belongs to the original mesh.
            base.rgb = lerp(base.rgb, rgb, detail.w);
        } else {
            float shade = 0.58 + 0.42 * pow(saturate(luminance(base.rgb) / cut), 0.72);
            base.rgb = lerp(base.rgb, rgb * shade, detail.w * tile.a);
        }
    }
    return base;
}

// A single group samples a bounded grid. This keeps per-edit cost independent of
// atlas size and avoids GPU-to-CPU readbacks while dragging a slider.
groupshared uint histogram[256];
groupshared uint visibleCount;
groupshared uint alphaSum;
groupshared float foldCut;

float percentile(bool skipBlack)
{
    uint dark = histogram[0] + histogram[1] + histogram[2];
    uint start = skipBlack && (visibleCount - dark) * 1000 > visibleCount * 15 ? 3 : 0;
    uint total = visibleCount - (start == 0 ? 0 : dark);
    uint count = 0;
    [loop] for (uint i = start; i < 256; ++i) {
        count += histogram[i];
        if (count * 100 >= total * 88) return i;
    }
    return 255;
}

float2 samplePoint(uint i, uint2 size)
{
    // Stratify large maps, avoiding a fixed phase on repeating weaves.
    uint2 cell = uint2(i % 64, i / 64);
    float2 shift = (float2((cell.yx * 13u + cell * 7u) & 31u) + 0.5) / 32.0;
    return (floor((float2(cell) + shift) * float2(size) / 64.0) + 0.5) / float2(size);
}

[numthreads(256, 1, 1)]
void Analyse(uint lane : SV_GroupIndex)
{
    histogram[lane] = 0;
    if (lane == 0) {
        visibleCount = 0;
        alphaSum = 0;
    }
    GroupMemoryBarrierWithGroupSync();
    uint visible = 0;
    uint sum = 0;
    [loop] for (uint i = lane; i < 4096; i += 256) {
        float4 base = sourceColor(samplePoint(i, dimensions.xy));
        if (base.a > 0) {
            InterlockedAdd(histogram[(uint)luminance(base.rgb)], 1);
            ++visible;
        }
        float a = originalNormal.SampleLevel(wrapSampler, samplePoint(i, dimensions.zw), mip.y).a;
        sum += flags.y == 0 || (flags.y & 4u) != 0u ? 115u : (uint)round(saturate(a) * 255.0);
    }
    InterlockedAdd(visibleCount, visible);
    InterlockedAdd(alphaSum, sum);
    GroupMemoryBarrierWithGroupSync();
    if (lane == 0) foldCut = max(8.0, percentile(false));
    GroupMemoryBarrierWithGroupSync();

    // The dye is applied to the transferred fabric, whose histogram may differ.
    if (flags.z != 0 && dye.w > 0) {
        histogram[lane] = 0;
        GroupMemoryBarrierWithGroupSync();
        [loop] for (uint j = lane; j < 4096; j += 256) {
            float4 mixed = transfer(samplePoint(j, dimensions.xy), foldCut);
            if (mixed.a > 0) InterlockedAdd(histogram[(uint)luminance(mixed.rgb)], 1);
        }
        GroupMemoryBarrierWithGroupSync();
    }
    if (lane == 0) {
        writeStats[0] = float4(foldCut, max(1.0, percentile(true)), alphaSum / (4096.0 * 255.0), 0);
    }
}

[numthreads(8, 8, 1)]
void Dye(uint3 p : SV_DispatchThreadID)
{
    if (any(p.xy >= dimensions.xy)) return;
    float2 uv = (float2(p.xy) + 0.5) / float2(dimensions.xy);
    float4 base = transfer(uv, stats[0].x);
    if (dye.w > 0) {
        float cut = stats[0].y;
        float lift = max(3.0, 0.10 * cut);
        float x = (luminance(base.rgb) + lift) / (cut + lift);
        float shade = lerp(1.0, pow(saturate(x), 0.88), detail.x);
        float shine = saturate(x - 1.0) * 0.28 * detail.x;
        base.rgb = lerp(base.rgb, dye.rgb * shade + (1.0 - dye.rgb) * shine, dye.w);
    }
    float gain = pow(max(0.035, surface.z * surface.w), 0.32);
    base.rgb = lerp(base.rgb, saturate(base.rgb * gain), saturate(surface.y));
    outputMap[p.xy] = base; // preserve the garment's original coverage, including lace
}

float4 decodeNormal(float4 value, uint format)
{
    if (format == 0) return float4(0, 0, 1, 115.0 / 255.0);
    float3 n = (format & 8u) != 0u ? value.xyz : encoded(value.xyz, format) * 2.0 - 1.0;
    if ((format & 4u) != 0u) {
        n.z = sqrt(saturate(1.0 - dot(n.xy, n.xy)));
        value.a = 115.0 / 255.0;
    }
    return float4(n, value.a);
}

float2 microNormal(float2 uv)
{
    float2 xy = rotateUV(uv) * transform.w;
    float x = xy.x, y = xy.y;
    if (preset == 1 || preset == 2) {
        float over = sin(x) * sin(y);
        return 0.35 * cos(xy) * float2(0.55 + over * 0.43, 0.55 - over * 0.43);
    }
    if (preset >= 4 && preset <= 6) {
        float noise = sin(x + sin(2.0 * y)) + cos(2.0 * y + cos(x));
        return 0.15 * float2(cos(2.0 * x + y + noise), sin(x + 2.0 * y + noise));
    }
    if (preset == 3) {
        return float2(0.04 * sin(x + y), 0.33 * sin(2.0 * y + sin(x) * 0.48));
    }
    return float2(0.12 * sin(x + y), 0.24 * cos(2.0 * y + sin(x)));
}

// Vanilla lighting stores specular intensity in the normal-map alpha channel.
float gloss(float alpha)
{
    float d = surface.z * surface.w;
    if (surface.x < 0 && surface.y < 0 && d == 1.0) return alpha;
    float r = surface.x < 0 ? 215.0 / 255.0 - 0.47 * alpha :
              saturate(surface.x - 0.16 * detail.x * 0.47 * (alpha - stats[0].z));
    float m = saturate(surface.y);
    float more = max(0.0, d - 1.0);
    float adjusted = r * (1.0 - 0.32 * saturate(more)) +
                     ((1.0 - saturate(d)) * 105.0 - more * 8.0) / 255.0;
    r = lerp(r, saturate(adjusted), m);
    float spec = saturate((preset == 0 ? 0.54 : 0.55) * d);
    return saturate((1.0 - r) * max(spec, m) * min(d, 2.0));
}

[numthreads(8, 8, 1)]
void Relief(uint3 p : SV_DispatchThreadID)
{
    if (any(p.xy >= dimensions.zw)) return;
    float2 uv = (float2(p.xy) + 0.5) / float2(dimensions.zw);
    float4 src = decodeNormal(originalNormal.SampleLevel(wrapSampler, uv, mip.y), flags.y);
    float3 n = src.xyz;
    if (flags.w != 0) {
        // Rotate tangent-space vectors along with the UV transform.
        float3 t = decodeNormal(fabricNormal.SampleLevel(wrapSampler, tiled(uv), mip.w), flags.w).xyz;
        t.xy = float2(t.x * transform.x - t.y * transform.y,
                      t.y * transform.x + t.x * transform.y);
        if (replace != 0) {
            n = lerp(n, t, detail.w);
            n = dot(n, n) > 1e-8 ? normalize(n) : float3(0, 0, 1);
        } else {
            // Whiteout blending retains the original garment's large folds.
            n.xy += t.xy * detail.w;
            n.z *= max(0.05, lerp(1.0, t.z, detail.w));
        }
    }
    n.xy *= detail.z;
    if (detail.y > 0) n.xy += detail.y * microNormal(uv);
    if ((flags.w != 0 && replace == 0) || detail.y > 0 || detail.z != 1) {
        n.z = max(0.08, n.z);
        n = normalize(n);
    }
    outputMap[p.xy] = float4(n * 0.5 + 0.5, gloss(src.a));
}
)HLSL"
