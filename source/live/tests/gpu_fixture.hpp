#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "gpu.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <vector>

namespace cf::gpu_test {
using Microsoft::WRL::ComPtr;
using Pixel = std::array<std::uint8_t, 4>;
using Image = std::vector<Pixel>;
using View = ComPtr<ID3D11ShaderResourceView>;

#define CHECK(x) do { if (!(x)) throw std::runtime_error("Failed: " #x); } while (false)

struct Fixture {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> ctx;
    gpu::Baker baker;

    explicit Fixture(UINT flags = 0) {
        CHECK(SUCCEEDED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, flags, nullptr, 0,
            D3D11_SDK_VERSION, device.GetAddressOf(), nullptr, ctx.GetAddressOf())));
    }

    View texture(UINT w, UINT h, const Image& image, DXGI_FORMAT format = DXGI_FORMAT_R8G8B8A8_UNORM) {
        CHECK(w * h == image.size());
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = w;
        desc.Height = h;
        desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
        desc.Format = format;
        desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        desc.Usage = D3D11_USAGE_IMMUTABLE;
        D3D11_SUBRESOURCE_DATA data{image.data(), w * 4, 0};
        ComPtr<ID3D11Texture2D> tex;
        CHECK(SUCCEEDED(device->CreateTexture2D(&desc, &data, tex.GetAddressOf())));
        View view;
        CHECK(SUCCEEDED(device->CreateShaderResourceView(tex.Get(), nullptr, view.GetAddressOf())));
        return view;
    }

    Image read(const View& view, UINT mip = 0) {
        CHECK(view);
        ComPtr<ID3D11Resource> resource;
        view->GetResource(resource.GetAddressOf());
        ComPtr<ID3D11Texture2D> texture;
        CHECK(SUCCEEDED(resource.As(&texture)));
        D3D11_TEXTURE2D_DESC desc{};
        texture->GetDesc(&desc);
        CHECK(desc.MipLevels > mip);
        CHECK(desc.Format == DXGI_FORMAT_R8G8B8A8_UNORM || desc.Format == DXGI_FORMAT_R8G8B8A8_TYPELESS);
        desc.BindFlags = desc.MiscFlags = 0;
        desc.Usage = D3D11_USAGE_STAGING;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Texture2D> copy;
        CHECK(SUCCEEDED(device->CreateTexture2D(&desc, nullptr, copy.GetAddressOf())));
        ctx->CopyResource(copy.Get(), resource.Get());
        UINT w = std::max(1u, desc.Width >> mip), h = std::max(1u, desc.Height >> mip);
        Image data(w*h);
        D3D11_MAPPED_SUBRESOURCE mapped{};
        CHECK(SUCCEEDED(ctx->Map(copy.Get(), mip, D3D11_MAP_READ, 0, &mapped)));
        for (UINT row = 0; row < h; ++row) {
            const auto* first = static_cast<const std::uint8_t*>(mapped.pData) + row * mapped.RowPitch;
            std::memcpy(data.data() + w * row, first, w * sizeof(Pixel));
        }
        ctx->Unmap(copy.Get(), mip);
        return data;
    }

    gpu::Output bake(const gpu::Input& input, const Style& style) {
        gpu::Output out;
        std::string error;
        if (!baker.bake(input, style, out, error)) throw std::runtime_error(error);
        CHECK(error.empty());
        return out;
    }
};

inline void nearPixel(Pixel actual, Pixel expected, int tolerance = 2) {
    for (int i = 0; i < 4; ++i) {
        if (std::abs(int(actual[i]) - int(expected[i])) <= tolerance) continue;
        throw std::runtime_error("Channel " + std::to_string(i) + " expected " +
                                 std::to_string(expected[i]) + ", got " + std::to_string(actual[i]));
    }
}
} // namespace cf::gpu_test
