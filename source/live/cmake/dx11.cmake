# Dear ImGui 1.91.9b assumes these allocations succeed. In a game, VRAM may
# already be full when the user opens the editor. Generate a checked backend
# in the build tree and leave the fetched or user-provided sources intact.
set(dx11_source "${imgui_SOURCE_DIR}/backends/imgui_impl_dx11.cpp")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${dx11_source}")
file(READ "${dx11_source}" backend)
function(dx11_check before after)
    string(FIND "${backend}" "${before}" offset)
    if(offset EQUAL -1)
        message(FATAL_ERROR "Unexpected ImGui DX11 backend. Use the pinned Dear ImGui 1.91.9b source.")
    endif()
    string(REPLACE "${before}" "${after}" checked "${backend}")
    set(backend "${checked}" PARENT_SCOPE)
endfunction()
dx11_check("IM_ASSERT(pTexture != nullptr);" "if (!pTexture) return;")
dx11_check("    ImGui_ImplDX11_CreateFontsTexture();" [=[
    if (!bd->pVertexConstantBuffer || !bd->pBlendState || !bd->pRasterizerState ||
        !bd->pDepthStencilState || !bd->pFontSampler)
        return false;
    ImGui_ImplDX11_CreateFontsTexture();]=])
dx11_check("    bd->pd3dDevice->AddRef();" [=[
    if (!bd->pd3dDevice)
    {
        io.BackendRendererUserData = nullptr;
        io.BackendRendererName = nullptr;
        io.BackendFlags &= ~ImGuiBackendFlags_RendererHasVtxOffset;
        IM_DELETE(bd);
        return false;
    }
    bd->pd3dDevice->AddRef();]=])
dx11_check([=[if (device->Map(bd->pIB, 0, D3D11_MAP_WRITE_DISCARD, 0, &idx_resource) != S_OK)
        return;]=] [=[if (device->Map(bd->pIB, 0, D3D11_MAP_WRITE_DISCARD, 0, &idx_resource) != S_OK)
    {
        device->Unmap(bd->pVB, 0);
        return;
    }]=])
set(dx11_checked "${CMAKE_CURRENT_BINARY_DIR}/imgui_impl_dx11_checked.cpp")
file(CONFIGURE OUTPUT "${dx11_checked}" CONTENT "${backend}" @ONLY)
unset(backend)
