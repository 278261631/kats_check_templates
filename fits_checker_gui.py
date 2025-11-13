#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FITS图像检测工具 - 图形界面版本
提供简单的GUI界面进行FITS文件检查
"""

import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext, messagebox
from pathlib import Path
import threading
from datetime import datetime
from fits_checker import FITSChecker


class FITSCheckerGUI:
    """FITS检查工具图形界面"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("FITS图像检查工具")
        self.root.geometry("800x600")
        
        # 设置样式
        self.style = ttk.Style()
        self.style.theme_use('clam')
        
        self.checker = None
        self.is_checking = False
        
        self.create_widgets()
        
    def create_widgets(self):
        """创建界面组件"""
        
        # 主框架
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 配置网格权重
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        main_frame.rowconfigure(3, weight=1)
        
        # 标题
        title_label = ttk.Label(
            main_frame, 
            text="FITS图像文件检查工具",
            font=('Arial', 16, 'bold')
        )
        title_label.grid(row=0, column=0, columnspan=3, pady=10)
        
        # 目录选择
        ttk.Label(main_frame, text="检查目录:").grid(row=1, column=0, sticky=tk.W, pady=5)
        
        self.dir_var = tk.StringVar(value=r"F:\template")
        dir_entry = ttk.Entry(main_frame, textvariable=self.dir_var, width=50)
        dir_entry.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        
        browse_btn = ttk.Button(main_frame, text="浏览...", command=self.browse_directory)
        browse_btn.grid(row=1, column=2, pady=5)
        
        # 选项
        options_frame = ttk.LabelFrame(main_frame, text="检查选项", padding="5")
        options_frame.grid(row=2, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=10)
        
        self.save_report_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            options_frame, 
            text="保存报告到文件", 
            variable=self.save_report_var
        ).grid(row=0, column=0, sticky=tk.W, padx=5)
        
        # 输出区域
        output_frame = ttk.LabelFrame(main_frame, text="检查输出", padding="5")
        output_frame.grid(row=3, column=0, columnspan=3, sticky=(tk.W, tk.E, tk.N, tk.S), pady=5)
        output_frame.columnconfigure(0, weight=1)
        output_frame.rowconfigure(0, weight=1)
        
        self.output_text = scrolledtext.ScrolledText(
            output_frame, 
            wrap=tk.WORD, 
            width=80, 
            height=20,
            font=('Consolas', 9)
        )
        self.output_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 进度条
        self.progress = ttk.Progressbar(
            main_frame, 
            mode='indeterminate',
            length=300
        )
        self.progress.grid(row=4, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=5)
        
        # 按钮区域
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=5, column=0, columnspan=3, pady=10)
        
        self.check_btn = ttk.Button(
            button_frame, 
            text="开始检查", 
            command=self.start_check,
            width=15
        )
        self.check_btn.grid(row=0, column=0, padx=5)
        
        self.clear_btn = ttk.Button(
            button_frame, 
            text="清空输出", 
            command=self.clear_output,
            width=15
        )
        self.clear_btn.grid(row=0, column=1, padx=5)
        
        self.exit_btn = ttk.Button(
            button_frame, 
            text="退出", 
            command=self.root.quit,
            width=15
        )
        self.exit_btn.grid(row=0, column=2, padx=5)
        
        # 状态栏
        self.status_var = tk.StringVar(value="就绪")
        status_bar = ttk.Label(
            main_frame, 
            textvariable=self.status_var, 
            relief=tk.SUNKEN,
            anchor=tk.W
        )
        status_bar.grid(row=6, column=0, columnspan=3, sticky=(tk.W, tk.E))
        
    def browse_directory(self):
        """浏览选择目录"""
        directory = filedialog.askdirectory(
            title="选择FITS文件目录",
            initialdir=self.dir_var.get()
        )
        if directory:
            self.dir_var.set(directory)
    
    def clear_output(self):
        """清空输出区域"""
        self.output_text.delete(1.0, tk.END)
        self.status_var.set("就绪")
    
    def log(self, message):
        """输出日志信息"""
        self.output_text.insert(tk.END, message + "\n")
        self.output_text.see(tk.END)
        self.root.update_idletasks()
    
    def start_check(self):
        """开始检查"""
        if self.is_checking:
            messagebox.showwarning("警告", "检查正在进行中，请稍候...")
            return
        
        directory = self.dir_var.get()
        if not directory or not Path(directory).exists():
            messagebox.showerror("错误", "请选择有效的目录！")
            return
        
        # 在新线程中运行检查
        thread = threading.Thread(target=self.run_check, args=(directory,))
        thread.daemon = True
        thread.start()
    
    def run_check(self, directory):
        """运行检查（在后台线程中）"""
        self.is_checking = True
        self.check_btn.config(state='disabled')
        self.progress.start()
        self.status_var.set("检查中...")
        
        try:
            self.log("=" * 80)
            self.log(f"开始检查目录: {directory}")
            self.log("=" * 80)
            
            # 创建检查器
            checker = FITSChecker(root_dir=directory)
            
            # 扫描文件
            self.log("\n正在扫描FITS文件...")
            issues = checker.scan_directory()
            
            # 生成报告
            self.log("\n生成检查报告...")
            report = checker.generate_report(issues)
            
            # 显示报告
            self.log("\n" + report)
            
            # 保存报告
            if self.save_report_var.get():
                # 使用时间戳生成文件名
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                report_file = Path(f"fits_check_report_{timestamp}.txt")
                with open(report_file, 'w', encoding='utf-8') as f:
                    f.write(report)
                self.log(f"\n报告已保存到: {report_file.absolute()}")
            
            self.status_var.set(f"检查完成！发现 {len(issues)} 个问题")
            
            if issues:
                messagebox.showinfo(
                    "检查完成", 
                    f"检查完成！\n发现 {len(issues)} 个问题\n请查看详细报告"
                )
            else:
                messagebox.showinfo(
                    "检查完成", 
                    "检查完成！\n未发现问题，所有文件正常！"
                )
                
        except Exception as e:
            self.log(f"\n错误: {str(e)}")
            self.status_var.set("检查失败")
            messagebox.showerror("错误", f"检查过程中发生错误:\n{str(e)}")
        
        finally:
            self.is_checking = False
            self.check_btn.config(state='normal')
            self.progress.stop()


def main():
    """主函数"""
    try:
        root = tk.Tk()
        app = FITSCheckerGUI(root)
        root.mainloop()
    except Exception as e:
        messagebox.showerror("错误", f"程序启动失败:\n{str(e)}")


if __name__ == '__main__':
    main()

