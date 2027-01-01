#pragma once
#include "style.hpp"
#include <d3d11.h>
#include <wrl/client.h>
#include <filesystem>
#include <list>
#include <memory>
#include <vector>

namespace cf {
using ViewPtr = Microsoft::WRL::ComPtr<ID3D11ShaderResourceView>;
class Textures {
public:
    explicit Textures(std::filesystem::path directory);
    ~Textures();
    // Call these serially on the render thread. Only file reads and decoding
    // run in the background. A null view with an empty error means pending.
    void refresh();
    void discardPending();
    const auto& names() const { return files; }
    ViewPtr request(ID3D11Device* device, const std::string& name, std::string& error);
    ViewPtr get(ID3D11Device* device, const std::string& name, std::string& error);

private:
    ViewPtr load(ID3D11Device*, const std::string&, std::string&, bool wait);
    struct Loader;
    struct Entry {
        std::string name;
        ViewPtr view;
        std::size_t bytes;
    };
    std::filesystem::path root;
    std::vector<std::string> files;
    std::list<Entry> cache;
    std::size_t used{};
    std::unique_ptr<Loader> loader;
};
}
