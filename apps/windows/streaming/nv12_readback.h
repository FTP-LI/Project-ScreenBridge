// Convert captured BGRA textures on the capture device before CPU readback.
#pragma once
struct Nv12Converter {
    winrt::com_ptr<ID3D11VideoDevice> video;
    winrt::com_ptr<ID3D11VideoContext> context;
    winrt::com_ptr<ID3D11VideoProcessorEnumerator> formats;
    winrt::com_ptr<ID3D11VideoProcessor> processor;
    winrt::com_ptr<ID3D11Texture2D> input;
    winrt::com_ptr<ID3D11Texture2D> output;
    winrt::com_ptr<ID3D11VideoProcessorInputView> inView;
    winrt::com_ptr<ID3D11VideoProcessorOutputView> outView;

    void create(ID3D11Device* device, ID3D11DeviceContext* immediate, D3D11_TEXTURE2D_DESC desc) {
        winrt::check_hresult(device->QueryInterface(IID_PPV_ARGS(video.put())));
        winrt::check_hresult(immediate->QueryInterface(IID_PPV_ARGS(context.put())));
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC content{};
        content.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        content.InputFrameRate = content.OutputFrameRate = {60, 1};
        content.InputWidth = content.OutputWidth = desc.Width;
        content.InputHeight = content.OutputHeight = desc.Height;
        content.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        winrt::check_hresult(video->CreateVideoProcessorEnumerator(&content, formats.put()));
        winrt::check_hresult(video->CreateVideoProcessor(formats.get(), 0, processor.put()));
        desc.Usage = D3D11_USAGE_DEFAULT;
        desc.MiscFlags = desc.CPUAccessFlags = 0;
        desc.BindFlags = D3D11_BIND_RENDER_TARGET;
        winrt::check_hresult(device->CreateTexture2D(&desc, nullptr, input.put()));
        desc.Format = DXGI_FORMAT_NV12;
        winrt::check_hresult(device->CreateTexture2D(&desc, nullptr, output.put()));
        D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC in{};
        in.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
        winrt::check_hresult(video->CreateVideoProcessorInputView(input.get(), formats.get(), &in, inView.put()));
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC out{};
        out.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
        winrt::check_hresult(video->CreateVideoProcessorOutputView(output.get(), formats.get(), &out, outView.put()));
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE source{};
        source.RGB_Range = 0; // full-range desktop RGB
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE dest{};
        dest.YCbCr_Matrix = 1; // BT.709
        dest.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
        context->VideoProcessorSetStreamColorSpace(processor.get(), 0, &source);
        context->VideoProcessorSetOutputColorSpace(processor.get(), &dest);
        context->VideoProcessorSetStreamAutoProcessingMode(processor.get(), 0, FALSE);
    }

    void convert(ID3D11DeviceContext* immediate, ID3D11Texture2D* frame) {
        immediate->CopyResource(input.get(), frame);
        D3D11_VIDEO_PROCESSOR_STREAM stream{};
        stream.Enable = TRUE;
        stream.pInputSurface = inView.get();
        winrt::check_hresult(context->VideoProcessorBlt(processor.get(), outView.get(), 0, 1, &stream));
    }
};
