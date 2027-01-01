#include "textures.hpp"
#include <wincodec.h>
#include <algorithm>
#include <bit>
#include <condition_variable>
#include <cstring>
#include <fstream>
#include <mutex>
#include <span>
#include <thread>
#include <utility>

namespace cf {
namespace {
using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;
constexpr UINT maxEdge = 4096;
constexpr std::size_t maxImageBytes = 96 * 1024 * 1024;
constexpr std::size_t cacheLimit = 128 * 1024 * 1024;

struct Image {
    UINT width{}, height{};
    DXGI_FORMAT format{};
    std::vector<D3D11_SUBRESOURCE_DATA> mips;
    std::vector<unsigned char> storage;  // owns all pixels referenced by mips
    std::size_t bytes{};
    bool dimensions() const { return width && height && width <= maxEdge && height <= maxEdge; }
};

constexpr UINT tag(char a, char b, char c, char d) {
    return UINT(a) | (UINT(b)<<8) | (UINT(c)<<16) | (UINT(d)<<24);
}

// Reject arrays, cubes, volumes, corrupt mip chains, and formats the baker cannot sample.
// Replacement colors are handled in sRGB byte space by the baker; normals are linear data.
bool dds(Image& im) {
    const auto& data = im.storage;
    if (data.size() < 128) return false;
    auto word = [&](int offset) {
        UINT value;
        std::memcpy(&value, data.data()+offset, 4);
        return value;
    };
    if (word(0) != tag('D','D','S',' ') || word(4) != 124 || word(76) != 32 ||
        word(24) > 1 || (word(112) & 0x20fe00)) return false;
    im.width = word(16);
    im.height = word(12);
    if (!im.dimensions()) return false;
    const UINT count = std::max(1u, word(28));
    if (count > UINT(std::bit_width(std::max(im.width, im.height)))) return false;
    std::size_t cursor = 128;
    if (word(80) & 4) {
        switch (word(84)) {
        case tag('D','X','1','0'):
            if (data.size() < 148 || word(132) != 3 || (word(136) & 4) || word(140) != 1) return false;
            cursor = 148;
            switch (word(128)) {
            case 28: case 29: im.format = DXGI_FORMAT_R8G8B8A8_UNORM; break;
            case 87: case 91: im.format = DXGI_FORMAT_B8G8R8A8_UNORM; break;
            case 88: case 93: im.format = DXGI_FORMAT_B8G8R8X8_UNORM; break;
            case 71: case 72: im.format = DXGI_FORMAT_BC1_UNORM; break;
            case 74: case 75: im.format = DXGI_FORMAT_BC2_UNORM; break;
            case 77: case 78: im.format = DXGI_FORMAT_BC3_UNORM; break;
            case 83: im.format = DXGI_FORMAT_BC5_UNORM; break;
            case 84: im.format = DXGI_FORMAT_BC5_SNORM; break;
            case 98: case 99: im.format = DXGI_FORMAT_BC7_UNORM; break;
            default: return false;
            }
            break;
        case tag('D','X','T','1'): im.format = DXGI_FORMAT_BC1_UNORM; break;
        case tag('D','X','T','3'): im.format = DXGI_FORMAT_BC2_UNORM; break;
        case tag('D','X','T','5'): im.format = DXGI_FORMAT_BC3_UNORM; break;
        case tag('A','T','I','2'):
        case tag('B','C','5','U'): im.format = DXGI_FORMAT_BC5_UNORM; break;
        case tag('B','C','5','S'): im.format = DXGI_FORMAT_BC5_SNORM; break;
        default: return false;
        }
    } else if ((word(80) & 64) && word(88)==32 && word(96)==0xff00) {
        if (word(92)==0xff && word(100)==0xff0000 && word(104)==0xff000000)
            im.format = DXGI_FORMAT_R8G8B8A8_UNORM;
        else if (word(92)==0xff0000 && word(100)==0xff && (word(104)==0 || word(104)==0xff000000))
            im.format = word(104) ? DXGI_FORMAT_B8G8R8A8_UNORM : DXGI_FORMAT_B8G8R8X8_UNORM;
        else return false;
    } else return false;
    const bool bc = im.format != DXGI_FORMAT_R8G8B8A8_UNORM &&
        im.format != DXGI_FORMAT_B8G8R8A8_UNORM && im.format != DXGI_FORMAT_B8G8R8X8_UNORM;
    for (UINT level=0; level<count; ++level) {
        UINT w = std::max(1u, im.width >> level), h = std::max(1u, im.height >> level);
        UINT stride = bc ? ((w+3)/4) * (im.format==DXGI_FORMAT_BC1_UNORM ? 8u : 16u) : w*4;
        UINT size = stride * (bc ? (h+3)/4 : h);
        if (size > data.size()-cursor) return false;
        im.mips.push_back({data.data()+cursor, stride, size});
        im.bytes += size;
        cursor += size;
    }
    return true;
}

bool png(std::span<unsigned char> data, Image& im) {
    constexpr unsigned char magic[]{137,80,78,71,13,10,26,10};
    if (data.size()<8 || std::memcmp(data.data(), magic, 8)) return false;
    struct Apartment {
        HRESULT init = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        ~Apartment() { if (SUCCEEDED(init)) CoUninitialize(); }
    } apartment;
    if (FAILED(apartment.init) && apartment.init != RPC_E_CHANGED_MODE) return false;
    ComPtr<IWICImagingFactory> factory;
    ComPtr<IWICStream> stream;
    ComPtr<IWICBitmapDecoder> decoder;
    ComPtr<IWICBitmapFrameDecode> frame;
    ComPtr<IWICFormatConverter> convert;
    if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                                IID_PPV_ARGS(factory.GetAddressOf()))) ||
        FAILED(factory->CreateStream(stream.GetAddressOf())) ||
        FAILED(stream->InitializeFromMemory(data.data(), static_cast<DWORD>(data.size()))) ||
        FAILED(factory->CreateDecoder(GUID_ContainerFormatPng, nullptr, decoder.GetAddressOf())) ||
        FAILED(decoder->Initialize(stream.Get(), WICDecodeMetadataCacheOnDemand)) ||
        FAILED(decoder->GetFrame(0, frame.GetAddressOf())) ||
        FAILED(frame->GetSize(&im.width, &im.height)) || !im.dimensions() ||
        FAILED(factory->CreateFormatConverter(convert.GetAddressOf())) ||
        FAILED(convert->Initialize(frame.Get(), GUID_WICPixelFormat32bppRGBA, WICBitmapDitherTypeNone,
                                   nullptr, 0, WICBitmapPaletteTypeCustom))) return false;
    const UINT size = im.width * im.height * 4;
    im.storage.resize(size);
    if (FAILED(convert->CopyPixels(nullptr, im.width*4, size, im.storage.data()))) return false;
    im.mips.push_back({im.storage.data(), im.width*4, size});
    im.bytes = size;
    im.format = DXGI_FORMAT_R8G8B8A8_UNORM;
    return true;
}

const char* decode(const fs::path& root, const std::string& name, Image& im) {
    const auto path = root / fs::path(std::u8string(name.begin(), name.end()));
    std::ifstream f(path, std::ios::ate|std::ios::binary);
    const auto size = f.tellg();
    if (size < 8 || size > std::streamoff(maxImageBytes)) return "Unreadable or oversized texture: ";
    std::vector<unsigned char> bytes(static_cast<std::size_t>(size));
    f.seekg(0);
    if (!f.read(reinterpret_cast<char*>(bytes.data()), size)) return "Cannot read texture: ";
    if (bytes.front()==137) {
        if (png(bytes, im)) return nullptr;
    } else {
        im.storage = std::move(bytes);
        if (dds(im)) return nullptr;
    }
    return "Invalid or unsupported texture: ";
}
}

struct Textures::Loader {
    struct Job {
        explicit Job(const std::string& file) : name(file) {}
        const std::string name;
        Image image;
        const char* failure{};
        bool done{};
    };
    using Item = std::shared_ptr<Job>;
    const fs::path root;
    std::mutex guard;
    std::condition_variable_any changed;
    std::list<Item> queue;
    std::jthread worker; // destroyed first, stops and joins before other fields go away

    explicit Loader(const fs::path& directory)
        : root(directory), worker([this](std::stop_token stop) { run(stop); }) {}

    void run(std::stop_token stop) {
        for (;;) {
            Item job;
            {
                std::unique_lock lock(guard);
                changed.wait(lock, stop, [&] {
                    auto it = std::ranges::find_if(queue, [](const Item& item) { return !item->done; });
                    if (it == queue.end()) return false;
                    job = *it;
                    return true;
                });
                if (stop.stop_requested()) return;
            }
            try {
                job->failure = decode(root, job->name, job->image);
            } catch (...) {
                job->failure = "Cannot decode texture: ";
            }
            if (job->failure) job->image = {};
            {
                std::lock_guard lock(guard);
                job->done = true;
            }
            changed.notify_all();
        }
    }

    Item take(const std::string& name, bool wait) {
        std::unique_lock lock(guard);
        auto it = std::ranges::find_if(queue, [&](const Item& item) { return item->name == name; });
        if (it == queue.end()) {
            queue.push_front(std::make_shared<Job>(name));
            // Two pairs of diffuse/normal maps can be requested concurrently.
            if (queue.size() > 4) queue.pop_back();
            changed.notify_one();
        } else {
            queue.splice(queue.begin(), queue, it);
        }
        auto job = queue.front();
        if (wait) changed.wait(lock, [&] { return job->done; });
        if (!job->done) return {};
        queue.pop_front();
        return job;
    }

    void clear() {
        // An in-flight decode may finish, but can only update its detached job.
        std::lock_guard lock(guard);
        queue.clear();
    }
};

Textures::Textures(fs::path directory) : root(std::move(directory)) {}
Textures::~Textures() = default;

void Textures::discardPending() {
    if (loader) loader->clear();
}

void Textures::refresh() {
    discardPending();
    files.clear();
    cache.clear();
    used = 0;
    std::error_code ec;
    constexpr auto mode = fs::directory_options::skip_permission_denied;
    fs::recursive_directory_iterator it(root, mode, ec), end;
    for (int visited=0; !ec && it!=end && visited<8192 && files.size()<1024; it.increment(ec), ++visited) {
        const auto& path = it->path();
        const auto attr = GetFileAttributesW(path.c_str());
        if (attr == INVALID_FILE_ATTRIBUTES || (attr & FILE_ATTRIBUTE_REPARSE_POINT) || it.depth() >= 5) {
            it.disable_recursion_pending();
            continue;
        }
        if (attr & FILE_ATTRIBUTE_DIRECTORY) continue;
        auto relative = path.lexically_relative(root).generic_u8string();
        std::string name(relative.begin(), relative.end());
        if (textureName(name)) files.push_back(std::move(name));
    }
    std::ranges::sort(files);
}

ViewPtr Textures::get(ID3D11Device* device, const std::string& name, std::string& error) {
    return load(device, name, error, true);
}

ViewPtr Textures::request(ID3D11Device* device, const std::string& name, std::string& error) {
    return load(device, name, error, false);
}

ViewPtr Textures::load(ID3D11Device* device, const std::string& requested, std::string& error, bool wait) {
    error.clear();
    // Use the catalog spelling for disk, pending jobs and cache keys. A mod
    // update can change only the capitalization of a file in an old save.
    auto file = std::lower_bound(files.begin(), files.end(), requested);
    if (file == files.end() || *file != requested) {
        file = std::ranges::find_if(files, [&](const auto& item) { return sameTexturePath(item, requested); });
    }
    if (!device || file == files.end()) {
        error = "Texture not found: " + requested;
        return {};
    }
    const auto& name = *file;
    auto it = std::ranges::find(cache, name, &Entry::name);
    if (it != cache.end()) {
        ComPtr<ID3D11Device> owner;
        it->view->GetDevice(owner.GetAddressOf());
        if (owner.Get() == device) {
            cache.splice(cache.begin(), cache, it);
            return cache.front().view;
        }
        cache.clear();
        used = 0;
    }
    try {
        if (!loader) loader = std::make_unique<Loader>(root);
    } catch (const std::system_error&) {
        error = "Cannot start texture loader";
        return {};
    }
    auto job = loader->take(name, wait);
    if (!job) return {};
    if (job->failure) {
        error = job->failure + name;
        return {};
    }
    const auto& im = job->image;
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = im.width;
    desc.Height = im.height;
    desc.Format = im.format;
    desc.MipLevels = static_cast<UINT>(im.mips.size());
    desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    desc.Usage = D3D11_USAGE_IMMUTABLE;
    ComPtr<ID3D11Texture2D> tex;
    ViewPtr view;
    if (FAILED(device->CreateTexture2D(&desc, im.mips.data(), tex.GetAddressOf())) ||
        FAILED(device->CreateShaderResourceView(tex.Get(), nullptr, view.GetAddressOf()))) {
        error = "Cannot upload texture: " + name;
        return {};
    }
    while (!cache.empty() && (used + im.bytes > cacheLimit || cache.size() >= 16)) {
        used -= cache.back().bytes;
        cache.pop_back();
    }
    cache.push_front({name, view, im.bytes});
    used += im.bytes;
    return view;
}
}
