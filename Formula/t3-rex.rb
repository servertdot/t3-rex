class T3Rex < Formula
  desc "Open T3 Code in Rex over SSH on macOS"
  homepage "https://github.com/servertdot/t3-rex"
  head "git@github.com:servertdot/t3-rex.git", branch: "main", using: :git

  depends_on "go" => :build
  depends_on :macos

  def install
    ENV["CGO_ENABLED"] = "0"
    system "go", "build", *std_go_args(ldflags: "-s -w"), "."
    bin.install_symlink "t3-rex" => "t3-rex-forward"
  end

  test do
    assert_match "t3-rex setup", shell_output("#{bin}/t3-rex --help")
  end
end
