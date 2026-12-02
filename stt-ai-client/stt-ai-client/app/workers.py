from PySide6.QtCore import QThread, Signal


class AnalysisWorker(QThread):
    success = Signal(dict)
    error = Signal(str)
    status_message = Signal(str)

    def __init__(self, api_client, file_paths):
        super().__init__()

        self.api_client = api_client
        self.file_paths = file_paths

    def run(self):
        try:
            self.status_message.emit(
                "음성파일을 서버에 업로드하고 있습니다."
            )

            upload_result = self.api_client.upload_files(
                self.file_paths
            )

            # 업로드 결과 중 실패 파일이 있으면
            # 분석 요청을 보내지 않고 오류를 표시한다.
            upload_files = upload_result.get(
                "files",
                [],
            )

            failed_uploads = [
                item
                for item in upload_files
                if not item.get("success", False)
            ]

            if failed_uploads:
                messages = [
                    (
                        f"{item.get('filename', '')}: "
                        f"{item.get('message', '업로드 실패')}"
                    )
                    for item in failed_uploads
                ]

                raise RuntimeError(
                    "\n".join(messages)
                )

            self.status_message.emit(
                "업로드 완료. 분석 대기열에 등록하고 있습니다."
            )

            analyze_result = (
                self.api_client.start_analysis()
            )

            # 서버는 HTTP 200이어도 success=False를
            # 반환할 수 있으므로 반드시 확인한다.
            if not analyze_result.get(
                "success",
                False,
            ):
                raise RuntimeError(
                    analyze_result.get(
                        "message",
                        "분석 대기열 등록에 실패했습니다.",
                    )
                )

            self.status_message.emit(
                analyze_result.get(
                    "message",
                    "분석 요청이 대기열에 등록되었습니다.",
                )
            )

            self.success.emit({
                "upload": upload_result,
                "analyze": analyze_result,
            })

        except Exception as error:
            self.error.emit(
                str(error)
            )
